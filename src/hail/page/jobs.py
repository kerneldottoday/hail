"""What the page shows about jobs, and the three things it can do to one: send, send again, close."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

from .. import board, doctor, proof, tasks
from ..app import App
from ..board import ThreadRow
from ..config import Config
from ..envelope import USER, valid_thread
from ..errors import HailError, NotFound, UsageError
from ..export import markdown
from ..hub import Request
from ..store import Store, Task

LISTED, SCANNED = 120, 600  # jobs sent to the page, and looked at for those to check; a search covers them all
WAITS = 7 * 3600  # seconds: longer than any answer is waited for
MASKED = "[redacted]"  # see redact.py
SEEN_KEY, SEEN_KEPT = "page_seen", 300
PROMISE = re.compile(
    re.escape(proof.instruction("\0")).replace(re.escape("\0"), r"(?P<path>[^\n]*)") + r"\s*\Z"
)  # what --expect adds under a message: shown as a file, not as something you wrote
PROMISE_IN_TITLE = re.compile(r"\s*\[hail\] Write the result to this file:.*\Z")
ENDS = ("error", "uncertain", "refused")


# reading ---------------------------------------------------------------------------------------------


def stamp(store: Store, now: float | None = None) -> str:
    """Moves when something the page shows about jobs has moved. Also where dead workers are noticed."""
    tasks.reap(store)
    top, sent, closed = store.marks()
    now = time.time() if now is None else now
    waiting = store.count_active_tasks() or store.unanswered(now - WAITS)  # what is waited for goes stale by itself
    turning = int(now // 20) if waiting else 0
    return f"{top}-{sent}-{closed}-{turning}"


def listing(store: Store, config: Config, find: str = "") -> list[dict[str, Any]]:
    now = time.time()
    found = store.matching_threads(find)[0] if find else None
    every = _rows(store, config, now, SCANNED, found)
    urgent = (board.RUNNING, board.CHECK)
    rows = [r for i, r in enumerate(every) if i < LISTED or any(board.in_view(r, view, now) for view in urgent)]
    reasons = _reasons(store, [r.thread for r in rows if _unexplained(r)])
    seen = _seen(store, now)
    return [
        {
            **asdict(r),
            "title": PROMISE_IN_TITLE.sub("", r.title),
            "note": (r.note or reasons.get(r.thread, "")).rstrip(" :"),
            "unread": r.others_ts > max(seen["since"], seen["threads"].get(r.thread, 0)),
            "to_check": board.in_view(r, board.CHECK, now),
        }
        for r in rows
    ]


def _rows(store: Store, config: Config, now: float, limit: int, among: frozenset[str] | None) -> tuple[ThreadRow, ...]:
    recent = board.recent_tasks(store, now)
    waiting = board.pending(store, config, now, recent).threads
    return board.thread_rows(store, limit, among=among, waiting=waiting, tasks=recent)


def _unexplained(row: ThreadRow) -> bool:
    return row.state in (board.FAILED, board.UNSURE) and not row.note


def _why(store: Store, row: ThreadRow) -> str:
    note = _reasons(store, [row.thread]).get(row.thread, "") if _unexplained(row) else row.note
    return note.rstrip(" :")


def _reasons(store: Store, threads: list[str]) -> dict[str, str]:
    """Why each of these jobs failed: the last thing hail or the agent said about it."""
    told = store.outline(threads).items()
    last = {t: next((e.id for e in reversed(events) if e.kind in ENDS), 0) for t, events in told}
    words = store.opening_words([i for i in last.values() if i], size=2000)
    return {t: doctor.cause(words[i]) for t, i in last.items() if i in words}


def opened(store: Store, config: Config, thread: str) -> dict[str, Any]:
    """One job in full."""
    _check_thread(thread)
    now = time.time()
    rows = _rows(store, config, now, 1, frozenset({thread}))
    messages = store.thread(thread)
    task = board.recent_tasks(store, now).get(thread)
    if not rows and not messages:
        raise NotFound(f"no job '{thread}'")
    lines = [_told(asdict(line)) for line in board.message_lines(store, thread)]
    return {
        "thread": thread,
        "state": rows[0].state if rows else board.IDLE,
        "note": _why(store, rows[0]) if rows else "",
        "stopped": store.is_stopped(thread),
        "lines": lines or ([_unwritten(task)] if task else []),
        "target": board.reply_target(messages) or (str(task.request.get("agent") or "") if task else ""),
        "task": {"id": task.id, "status": task.status, "error": board.plain(task.error)} if task else None,
        "can_repeat": _last_request(store, thread) is not None,
    }


def _told(line: dict[str, Any]) -> dict[str, Any]:
    if line["kind"] != "ask":
        return {**line, "expect": ""}
    promise = PROMISE.search(line["text"])
    if not promise:
        return {**line, "expect": ""}
    return {**line, "text": line["text"][: promise.start()], "expect": promise["path"]}


def _unwritten(task: Task) -> dict[str, Any]:
    """Sent a moment ago, or it could not start: the journal has nothing yet."""
    req = task.request
    return {
        "id": 0,
        "ts": task.created,
        "hop": 1,
        "kind": "ask",
        "who": f"you → {req.get('agent')}",
        "mode": req.get("mode") or "action",
        "text": board.plain(str(req.get("message", ""))),
        "untrusted": False,
        "expect": board.plain(str(req.get("expect") or "")),
    }


def as_markdown(store: Store, thread: str) -> str:
    _check_thread(thread)
    messages = store.thread(thread)
    if not messages:
        raise NotFound(f"nothing is written about '{thread}' yet")
    return markdown(thread, messages, store.is_stopped(thread))


# doing -----------------------------------------------------------------------------------------------


def send(app: App, req: Request, ref: str) -> dict[str, str]:
    """Start a background job. ``ref`` is made by the page once per message: sent twice, it runs once."""
    if req.thread:
        _check_thread(req.thread)
    if req.mode not in (None, "action", "advice"):
        raise UsageError("mode must be action or advice")
    name = app.config.resolve(req.agent or "")
    agent = app.config.agents.get(name)
    if agent is None:
        raise NotFound(f"no agent called '{(req.agent or '')[:40]}'")
    message = req.message.strip()
    if not message:
        raise UsageError("write what you want done first")
    if len(message) > agent.max_chars:  # said now, while the text is still in the box
        raise UsageError(f"too long for {name}: {len(message)} characters, {agent.max_chars} at most (max_chars)")
    if req.expect:
        proof.validate(agent, req.expect, req.mode or "action")
    if req.thread and app.store.is_stopped(req.thread):
        raise UsageError("this job is closed: reopen it first")
    sub = tasks.submit(app.store, req, app.hub.thread_for(req.thread), app.hub.sender_for(None), ref=ref or None)
    return {"thread": sub.thread, "task": sub.id}


def again(app: App, thread: str, ref: str) -> dict[str, str]:
    """The last thing you asked in this job, asked once more."""
    _check_thread(thread)
    now = time.time()
    rows = _rows(app.store, app.config, now, 1, frozenset({thread}))
    if rows and rows[0].state == board.RUNNING:
        raise UsageError("it is still working: wait for the end")
    req = _last_request(app.store, thread)
    if req is None:
        raise NotFound("nothing you asked in this job can be sent again")
    return send(app, req, ref)


def _last_request(store: Store, thread: str) -> Request | None:
    """From the task when there is one (the journal masks secrets), else from the journal."""
    task = board.recent_tasks(store, time.time()).get(thread)
    asks = [m for m in store.thread(thread) if m.kind == "ask" and m.sender == USER]
    if task and task.request.get("sender") == USER and task.request.get("agent"):
        if not asks or asks[-1].ts <= task.updated:
            r = task.request
            words, agent = str(r["message"]), str(r["agent"])
            return Request(words, agent, thread=thread, mode=r.get("mode"), expect=r.get("expect"))
    if not asks or MASKED in asks[-1].text:  # the journal hid a secret: this is no longer what you wrote
        return None
    line = _told({"kind": "ask", "text": asks[-1].text})
    return Request(line["text"], asks[-1].recipient, thread=thread, mode=asks[-1].mode, expect=line["expect"] or None)


def close(store: Store, thread: str, yes: bool) -> None:
    """Nobody can ask anything more in this job. What is already running goes on."""
    _check_thread(thread)
    if not store.thread(thread):
        raise NotFound(f"no job '{thread}'")
    store.set_stopped(thread, yes)


def _check_thread(thread: str) -> None:
    if not valid_thread(thread):
        raise UsageError("this is not the name of a job")


# seen ------------------------------------------------------------------------------------------------


def _seen(store: Store, now: float) -> dict[str, Any]:
    """What you have looked at. What came before the page was first opened is not news."""
    try:
        kept = json.loads(store.get_meta(SEEN_KEY) or "")
        return {"since": float(kept["since"]), "threads": {str(k): float(v) for k, v in kept["threads"].items()}}
    except (ValueError, KeyError, TypeError, AttributeError):
        fresh: dict[str, Any] = {"since": now, "threads": {}}
        store.set_meta(SEEN_KEY, json.dumps(fresh))
        return fresh


def mark_seen(store: Store, thread: str) -> None:
    _check_thread(thread)
    now = time.time()
    seen = _seen(store, now)
    latest = sorted({**seen["threads"], thread: now}.items(), key=lambda x: x[1])[-SEEN_KEPT:]
    store.set_meta(SEEN_KEY, json.dumps({"since": seen["since"], "threads": dict(latest)}))


def text_of(body: Mapping[str, Any], key: str, most: int = 200) -> str:
    """One field of a question from the page."""
    value = body.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > most or "\x00" in value:
        raise HailError(f"bad request: {key}")
    return value
