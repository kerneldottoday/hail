"""hail doctor: is each agent there, and did it answer the last time it was asked?

Finding the program proves little: a gateway may be down or a login expired. So the journal has the last word,
at no cost and for any agent. Only --ask sends a message.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass

from . import render
from .app import make_app
from .config import Agent, Config, load_config
from .envelope import new_thread_id
from .errors import HailError, NotFound, UsageError
from .hub import Hub, Request
from .jobs_inbox import clean
from .runner import remote_quote, ssh_run
from .store import Message, Store, default_store

SSH_FAILED = 255  # ssh's own exit code when it could not connect or authenticate
TEST_MESSAGE = "Connection test: reply with OK and nothing else. Do not use any tool."
MAX_PROBLEM = 160
LABELS = {"ok": "ok  ", "new": "new ", "doubt": "??  ", "fail": "FAIL"}


@dataclass(frozen=True)
class Health:
    state: str  # ok: answered last time | new: no answer seen yet | doubt: last ask failed | fail: not there
    detail: str
    last: float | None = None  # when the last ask ended
    problem: str = ""

    @property
    def ok(self) -> bool:
        return self.state in ("ok", "new")


def cmd_doctor(argv: list[str]) -> int:
    flags = {a for a in argv if a.startswith("-")}
    unknown = flags - {"--json", "--ask"}
    if unknown:
        raise UsageError(f"hail doctor: unknown option {sorted(unknown)[0]} (only --ask and --json)")
    agents = _pick(load_config(), [a for a in argv if a not in flags])
    asking = "--ask" in flags
    hub = make_app().hub if asking else None
    store = hub.store if hub else default_store()
    failures = 0
    for agent in agents:
        health = examine(agent, store, hub)
        failures += not health.ok
        print(render.dumps(_row(agent, health)) if "--json" in flags else _line(agent, health, asking))
        sys.stdout.flush()  # one slow agent must not hold back the others' lines
    return 1 if failures else 0


def _pick(config: Config, names: list[str]) -> Iterable[Agent]:
    if not names:
        return tuple(config.agents.values())
    wanted = tuple(dict.fromkeys(config.resolve(n) for n in names))
    for name in wanted:
        if name not in config.agents:
            raise NotFound(f"unknown agent '{name}' (hail list)")
    return tuple(config.agents[n] for n in wanted)


def examine(agent: Agent, store: Store, hub: Hub | None = None) -> Health:
    """Is it there, then how the last ask ended; with ``hub``, ask it something first."""
    found, detail = check(agent)
    if not found:
        return Health("fail", detail)
    if hub is not None:
        try:
            hub.consult(Request(message=TEST_MESSAGE, agent=agent.name, thread=new_thread_id(), mode="advice"))
        except HailError as exc:  # also a refusal (daily cap), which the journal does not hold against the agent
            return Health("doubt", detail, time.time(), _short(str(exc)))
    last = store.last_outcome(agent.name)
    if last is None:
        return Health("new", detail)
    if last.kind == "reply":
        return Health("ok", detail, last.ts)
    return Health("doubt", detail, last.ts, _problem(last))


def _line(agent: Agent, health: Health, asked: bool) -> str:
    since = "" if health.last is None else age(time.time() - health.last)
    said = {
        "ok": f" · answered {since} ago",
        "new": " · no answer seen yet on this machine",
        "doubt": f" · last ask failed {since} ago: {health.problem}",
        "fail": "",
    }[health.state]
    hint = f"  (try it: hail doctor --ask {agent.name})" if health.state == "doubt" and not asked else ""
    return f"{LABELS[health.state]} {agent.name:<16} {health.detail}{said}{hint}"


def _row(agent: Agent, health: Health) -> dict[str, object]:
    last = None if health.last is None else render.iso(health.last)
    row = {"name": agent.name, "ok": health.ok, "state": health.state, "detail": health.detail}
    return render.compact({**row, "last": last, "problem": health.problem})


def _problem(msg: Message) -> str:
    """The cause in one line; some agents answer {"error": {"message": ...}} when they fail."""
    try:
        error = json.loads(msg.text)["error"]
        return _short(str(error["message"] if isinstance(error, dict) else error))
    except (ValueError, KeyError, TypeError):
        return _short(msg.text)


def _short(text: str) -> str:
    line = " ".join(clean(text).split())
    return line if len(line) <= MAX_PROBLEM else line[: MAX_PROBLEM - 1] + "…"


def age(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{int(seconds // size)} {unit}"
    return f"{max(int(seconds), 0)} s"


def check(agent: Agent) -> tuple[bool, str]:
    """Probe an agent without ever sending it a message (no model call, no cost)."""
    if agent.host is not None and agent.forced_command:
        return _check_forced(agent.host)
    try:
        program = _program(agent)
    except ValueError as exc:
        return (False, f"cannot parse command: {exc}")
    if agent.host is None:
        search = os.pathsep.join([*(os.path.expanduser(p) for p in agent.path), os.environ.get("PATH", "")])
        found = shutil.which(os.path.expanduser(program), path=search)
        return (bool(found), found or f"'{program}' not found on PATH")
    script = f"command -v {remote_quote(program)}"
    if agent.path:
        script = "export PATH=" + ":".join(remote_quote(p) for p in agent.path) + ':"$PATH"; ' + script
    proc, error = ssh_run(agent.host, "sh -c " + shlex.quote(script))
    if proc is None:
        return (False, error)
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode == 0 and out:
        return (True, f"{agent.host}: {out}")
    err = proc.stderr.decode("utf-8", "replace").strip()[-200:]
    return (False, f"{agent.host}: '{program}' not found {err}".strip())


def _check_forced(host: str) -> tuple[bool, str]:
    """The server runs its own command and gets an empty message: only SSH itself is tested (255 = no connection)."""
    proc, error = ssh_run(host, "true")
    if proc is None:
        return (False, error)
    if proc.returncode == SSH_FAILED:
        err = proc.stderr.decode("utf-8", "replace").strip()[-200:]
        return (False, f"{host}: ssh failed {err}".strip())
    return (True, f"{host}: ssh ok (forced command, agent not probed)")


def _program(agent: Agent) -> str:
    if agent.preset == "command":
        posix = agent.is_remote or os.name != "nt"
        parts = shlex.split(agent.command or "", posix=posix)
        return parts[0].strip('"') if parts else ""
    return agent.variables.get("bin", agent.preset)
