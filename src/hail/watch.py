"""The work agents do on their own, on a schedule: hail looks for itself, instead of repeating their "ok".

A job is in trouble when it did not start, when its last run failed, when it says "ok" without having written its
report, or when that report fails one of the user's checks (``job = "name*"`` in rules.py). The rules only use what
the feed says: one that says nothing about reports is not accused of losing them.

The Claude Code plugin runs ``hail _watch`` when a session starts. It looks at most once an hour, tells each new
trouble once (again a week later if it lasts), and never repeats the agent's words: Claude reads them with
``hail jobs``, marked as untrusted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from . import checks, feeds, jobs_inbox, liveness
from .access import is_agent
from .config import Agent, config_path, load_config
from .hub import secret_env
from .jobs_inbox import active, clean
from .notice import WAKE
from .rules import for_job
from .store import Store, default_store

GRACE = timedelta(hours=1)  # a busy scheduler starts a job a little late, a dead one never does
SLACK = timedelta(minutes=10)  # between a report and the end of its run
EVERY = 3600.0  # seconds between two looks, however many sessions start
DAY = 24 * 3600.0
AGAIN = 7 * DAY  # a trouble that lasts is told again
OUTAGE = 12 * 3600.0  # seconds out of reach before it is worth a word: your own connection may be the one down
GOOD = re.compile(r"\s*(ok|done|success|succeeded|completed?|silent)\b", re.I)
BAD = re.compile(r"fail|error|block|crash|time[ds]?[ _-]*out", re.I)
SAFE_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,31}")  # the agent may have chosen it: no room for a sentence
LOOKED, TOLD, DOWN, JUDGED = "watch_looked", "watch_told", "watch_down:", "watch_judged:"
ENDED = ("completed", "done", "finished")


@dataclass(frozen=True)
class Fault:
    what: str  # in hail's own words
    key: str  # the kind of trouble: the same from one run to the next; '' while it is not worth telling


# the rules ---------------------------------------------------------------------------------------------


def fault(row: Mapping[str, Any]) -> Fault | None:
    """What is wrong with a job, from what its feed says."""
    now = feeds.parse_time(row.get("clock")) or datetime.now(timezone.utc)  # their clock: ours may differ
    due, ran = feeds.parse_time(row.get("next_run")), feeds.parse_time(row.get("last_run"))
    status = str(row.get("last_status") or "")
    failed = (
        Fault(f"its last run failed{_on(ran)}", "failed") if BAD.search(status) and not GOOD.match(status) else None
    )
    if not active(dict(row)):  # a job that had one run to do and missed it has no next one to put it right
        ended = str(row.get("state")).lower() in ENDED
        return failed if ended and ran and now - ran < timedelta(seconds=AGAIN) else None
    if due and now - due > GRACE and row.get("running") is not True:
        return Fault(f"it should have run {_ago(now - due)} ago ({_utc(due)}) and has not", "late")
    lost = _lost(row["report"], ran) if ran and "report" in row and not failed else ""
    return Fault(f"it says its last run went well, but {lost}{_on(ran)}", "report") if lost else failed


def _lost(report: object, ran: datetime) -> str:
    if report is not None and not isinstance(report, dict):
        return ""  # a feed we do not understand proves nothing
    written = feeds.parse_time(report.get("at")) if report else None
    if report and written is None:
        return ""
    if written is None or written < ran - SLACK:
        return "the report is missing"
    return "the report is empty" if report and report.get("size") == 0 and report.get("silent") is not True else ""


def _ago(late: timedelta) -> str:
    hours = int(late.total_seconds() // 3600)
    count, unit = (hours // 24, "day") if hours >= 48 else (hours, "hour")
    return f"{count} {unit}{'s' if count > 1 else ''}"


def _utc(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _on(ran: datetime | None) -> str:
    return f" ({_utc(ran)})" if ran else ""


# looking -----------------------------------------------------------------------------------------------


def look(
    agents: Iterable[Agent], store: Store, show_all: bool = False, judge: bool = True
) -> tuple[list[dict[str, Any]], list[str]]:
    """The jobs of these agents, each with its ``problem`` ('' when hail sees none).

    ``judge``: run your checks on new reports. Not when an agent is asking: it only reads what is known already.
    """
    known = {a.name: a for a in agents}
    rows, errors = jobs_inbox.collect_jobs(known.values(), show_all=True)
    for name in known if not errors else {row["agent"] for row in rows}:
        if store.get_meta(DOWN + name):  # it answers: the outage is over, whoever was looking
            store.set_meta(DOWN + name, "")
    judged = [{**row, **_judge(known[row["agent"]], row, store, judge)} for row in rows]
    return [row for row in judged if show_all or active(row) or row["problem"]], errors


def _judge(agent: Agent, row: Mapping[str, Any], store: Store, judge: bool) -> dict[str, str]:
    found = fault(row) or _checked(agent, row, store, judge)
    return {"problem": found.what, "problem_key": found.key} if found else {"problem": "", "problem_key": ""}


def _checked(agent: Agent, row: Mapping[str, Any], store: Store, judge: bool) -> Fault | None:
    """Your checks on the last report. Each report is judged once, until you change the checks."""
    name, report = clean(row.get("name") or ""), row.get("report")
    rules = for_job(agent.checks, name) if active(dict(row)) else ()
    if not rules or not row.get("last_run") or (isinstance(report, dict) and report.get("silent") is True):
        return None
    path = report.get("path") if isinstance(report, dict) else None
    if not _usable(agent, path):
        names = ", ".join(f"'{r.name}'" for r in rules)
        return Fault(f"the check {names} could not run: the feed does not say where the report is", "unsure")
    mark = _digest([report, [[r.name, r.run] for r in rules]])
    place = JUDGED + _digest([agent.name, str(row.get("id"))])
    kept = _json(store.get_meta(place), dict)
    seen = kept.get("mark") == mark
    if seen and not kept.get("unsure"):
        return _verdict(str(kept.get("problem") or ""))
    if not judge:
        return None
    verdict = checks.run_for_job(agent, name, str(path), secret_env(load_config()))
    problem = "\n".join(part for part in (verdict.problem, verdict.output) if part)
    store.set_meta(place, json.dumps({"mark": mark, "problem": problem, "unsure": verdict.unsure}))
    if verdict.unsure:  # it could not run: tried again next time, and only told when that is no accident
        return Fault(problem, "unsure" if seen else "")
    return _verdict(problem)


def _verdict(problem: str) -> Fault | None:
    return Fault(problem, "check " + problem.split("\n", 1)[0]) if problem else None


def _usable(agent: Agent, path: object) -> bool:
    """The feed gives this path, and a shell line will carry it: one full path, and here a file that exists.

    cmd.exe reads the line after it has put the path in it: a quote would end the string and start a command.
    """
    if not isinstance(path, str) or not path.strip() or len(path) > 1000 or any(ord(c) < 32 or c == '"' for c in path):
        return False
    if agent.is_remote:
        return path.startswith("/")
    return os.path.isabs(path) and not path.startswith(("//", "\\\\")) and os.path.isfile(path)


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _json(raw: str | None, kind: type) -> Any:
    try:
        value = json.loads(raw or "")
    except ValueError:
        return kind()
    return value if isinstance(value, kind) else kind()


def cmd_jobs(argv: list[str]) -> int:
    opts = jobs_inbox.parse_options(argv)
    tz = feeds.resolve_tz(opts.tz)
    agents = jobs_inbox.feed_agents(opts.words[0] if opts.words else None)
    rows, errors = look(agents, default_store(), opts.show_all, judge=not is_agent())
    if opts.as_json:
        shown = [{k: v for k, v in row.items() if k != "problem_key"} for row in rows]
        print(json.dumps({"jobs": shown, "errors": errors}, ensure_ascii=False))
    else:
        print(jobs_inbox.render_jobs(rows, tz))
    return jobs_inbox.report(errors)


# telling Claude Code -----------------------------------------------------------------------------------


def hook(store: Store, raw: str, environ: Mapping[str, str], now: float | None = None) -> int:
    """Exit code for the plugin: WAKE when there is something new to tell."""
    now = time.time() if now is None else now
    if _json(raw, dict).get("hook_event_name") != "SessionStart" or not config_path().is_file():
        return 0
    if environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0" or environ.get("HAIL_THREAD"):
        return 0  # nobody is there to be told, or an agent that hail called: this is for you
    agents = [a for a in jobs_inbox.feed_agents() if a.watch]
    try:
        with liveness.hold(store.lock_path("jobs", "watch")):  # several sessions may start together
            if not agents or not _due(store, now):
                return 0
            store.set_meta(LOOKED, str(now))
            news = [line for agent in agents for line in _news(agent, store, now)]
    except liveness.AlreadyHeld:
        return 0
    if not news:
        return 0
    print(
        "hail: something went wrong with work that agents do on their own, on a schedule. It has nothing to do with "
        "this session: tell the user in a line or two, then go on. Names and details: hail jobs\n" + "\n".join(news),
        file=sys.stderr,
        flush=True,
    )
    return WAKE


def _due(store: Store, now: float) -> bool:
    try:
        last = float(store.get_meta(LOOKED) or 0)
    except ValueError:
        return True
    return not 0 <= now - last < EVERY  # a clock set back must not stop the watch


def _news(agent: Agent, store: Store, now: float) -> list[str]:
    """What was not told yet about this agent, without a word of its own."""
    try:
        rows, errors = look([agent], store)
    except Exception as exc:  # one feed that says something absurd must not silence the others
        rows, errors = [], [str(exc)]
    if errors:
        return _outage(agent, store, now)
    wrong = {f"{agent.name}/{_digest([r.get('id'), r['problem_key']])}": r for r in rows if r["problem_key"]}
    told = {k: at for k, at in _json(store.get_meta(TOLD), dict).items() if isinstance(at, (int, float))}
    fresh = [key for key in wrong if key not in told or now - told[key] >= AGAIN]
    # Repaired: forgotten, so that it is told if it comes back. After a day: a job that comes and goes is one trouble.
    others = {k: at for k, at in told.items() if k in wrong or now - at < DAY or not k.startswith(agent.name + "/")}
    store.set_meta(TOLD, json.dumps({**others, **dict.fromkeys(fresh, now)}))
    return [f"- {agent.name}, {_job(wrong[key])}: {_plainly(wrong[key])}" for key in fresh]


def _job(row: Mapping[str, Any]) -> str:
    name = str(row.get("id") or "")
    return f"job {name}" if SAFE_ID.fullmatch(name) else "one of its jobs"


def _plainly(row: Mapping[str, Any]) -> str:
    """A check prints what the report says, so only its verdict is repeated here."""
    return str(row["problem"]).split("\n", 1)[0]


def _outage(agent: Agent, store: Store, now: float) -> list[str]:
    down = _json(store.get_meta(DOWN + agent.name), dict)
    since = down.get("since") if isinstance(down.get("since"), (int, float)) else now
    late = now - since >= OUTAGE and not down.get("told")
    store.set_meta(DOWN + agent.name, json.dumps({"since": since, "told": bool(down.get("told")) or late}))
    if not late:
        return []
    when = _utc(datetime.fromtimestamp(since, timezone.utc))
    return [f"- {agent.name}: out of reach at every look since {when}, so its scheduled jobs cannot be looked at"]
