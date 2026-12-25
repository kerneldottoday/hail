"""Agents on the page: who is configured, who could be, and adding one without opening a file."""

from __future__ import annotations

import re
import shlex
import shutil
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .. import agents_file, board, doctor, render
from ..app import App
from ..config import LOCAL_HOSTS, Agent, Config, ConfigError, config_path, parse_agent
from ..errors import HailError, NotFound, UsageError
from ..presets import PRESETS
from ..rules import matching
from ..runner import CMD_SHIM_SUFFIXES, MESSAGE, ssh_run
from ..store import DAY, Store

LABELS = {
    "hermes": "Hermes",
    "openclaw": "OpenClaw",
    "claude": "Claude Code",
    "codex": "Codex",
    "agy": "Antigravity CLI",
    "gemini": "Gemini CLI",
    "opencode": "OpenCode",
    "goose": "goose",
    "ollama": "Ollama",
    "command": "Any command",
}
SETTINGS = ("bin", "model", "agent_id")  # what the page lets you fill in; the file takes all of them
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAX_HOSTS = 60
# where installers put programs that a non-interactive SSH session does not look
PLACES = "$HOME/.local/bin:$HOME/bin:$HOME/.npm-global/bin:$HOME/.bun/bin:/usr/local/bin:/opt/homebrew/bin"


def listing(config: Config, store: Store) -> list[dict[str, Any]]:
    since = time.time() - DAY
    return [_row(a, store, since) for a in config.agents.values()]


def _row(agent: Agent, store: Store, since: float) -> dict[str, Any]:
    return {
        "name": agent.name,
        "preset": agent.preset,
        "label": LABELS.get(agent.preset, agent.preset),
        "description": agent.description,
        "host": agent.host or "",
        "aliases": list(agent.aliases),
        "skills": list(agent.skills),
        "cost": agent.cost,
        "advice_enforced": render.agent_row(agent)["advice_enforced"],
        "can_expect": not agent.forced_command,
        "checks": [{"name": c.name, "file": c.file or ""} for c in agent.checks],
        "always_checked": bool(matching(agent.checks, None)),
        "calls_today": store.asks_to(agent.name, since),
        "daily_cap": agent.max_calls_per_day,
        "max_chars": agent.max_chars,
        "task_minutes": agent.task_timeout // 60,
    }


def health(app: App, name: str, ask: bool) -> dict[str, Any]:
    """Is it there, did it answer last time. ``ask`` sends it one short real message."""
    agent = app.config.agents.get(name)
    if agent is None:
        raise NotFound(f"no agent called '{name[:40]}'")
    found = doctor.examine(agent, app.store, app.hub if ask else None)
    return {"state": found.state, "detail": board.plain(found.detail), "last": found.last, "problem": found.problem}


# finding ---------------------------------------------------------------------------------------------


def nearby(config: Config) -> dict[str, Any]:
    """Agents installed on this computer that hail does not know yet, and the servers you already reach."""
    known = {a.preset for a in config.agents.values() if a.host is None}
    here = [p for p in PRESETS if p != "command" and p not in known and _reachable(p)]
    return {
        "here": [{"preset": p, "label": LABELS[p], "name": free_name(config, p), "bin": "", "host": ""} for p in here],
        "hosts": ssh_hosts(),
        "presets": [{"preset": p, "label": LABELS[p]} for p in PRESETS],
    }


def _reachable(preset: str) -> bool:
    """Installed, and able to receive a message (see runner.build: not through a Windows batch file)."""
    found = shutil.which(preset)
    inline = MESSAGE in PRESETS[preset].argv
    return bool(found) and not (inline and str(found).lower().endswith(CMD_SHIM_SUFFIXES))


def look(config: Config, host: str) -> list[dict[str, str]]:
    """The agents installed on a server: names of programs only, none of them is started."""
    host = _host(host)
    names = " ".join(p for p in PRESETS if p != "command")
    script = f'export PATH="$PATH:{PLACES}"; for p in {names}; do f=$(command -v "$p") && echo "hail:$p:$f"; done; true'
    proc, error = ssh_run(host, "sh -c " + shlex.quote(script))
    if proc is None:
        raise HailError(error)
    if proc.returncode != 0:
        said = board.one_line(proc.stderr.decode("utf-8", "replace"))[-200:]
        raise HailError(f"cannot look on {host}: {said or f'ssh ended with {proc.returncode}'}")
    known = {(a.preset, a.host) for a in config.agents.values()}
    found = []
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        mark, _, rest = line.partition(":")
        preset, _, path = rest.partition(":")
        if mark == "hail" and preset in PRESETS and path.startswith("/") and (preset, host) not in known:
            about = {"preset": preset, "label": LABELS[preset], "name": free_name(config, preset)}
            found.append({**about, "bin": board.plain(path), "host": host})
    return found


def _host(host: str) -> str:
    """The same rule as in the agents file: never an option of ssh."""
    host = host.strip()
    if host in LOCAL_HOSTS:
        raise UsageError("name a server, as you would write it after ssh")
    try:
        return parse_agent("server", {"preset": "claude", "host": host}).host or ""
    except ConfigError:
        raise UsageError(f"'{host[:60]}' is not a server name (use an SSH alias or user@host)") from None


def free_name(config: Config, wanted: str) -> str:
    taken = config.names()
    return next(n for i in range(1, len(taken) + 3) if (n := wanted if i == 1 else f"{wanted}-{i}") not in taken)


def ssh_hosts(path: Path | None = None) -> list[str]:
    """The aliases of ~/.ssh/config, patterns left out."""
    path = path or Path.home() / ".ssh" / "config"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found: dict[str, None] = {}
    for line in lines:
        words = re.split(r"[\s=]+", line.split("#", 1)[0].strip())
        if words[0].lower() == "host":
            found.update(dict.fromkeys(w.strip('"') for w in words[1:] if w and not re.search(r"[*?!]", w)))
    return list(found)[:MAX_HOSTS]


# changing --------------------------------------------------------------------------------------------


def add(body: Mapping[str, Any], template: str) -> None:
    fields = {k: _field(body, k) for k in ("name", "preset", "host", "command", *SETTINGS)}
    if fields["preset"] not in PRESETS:
        raise UsageError("choose what kind of agent it is")
    raw: dict[str, Any] = {"preset": fields["preset"]}
    if fields["host"].lower() not in LOCAL_HOSTS:
        raw["host"] = _host(fields["host"])
    if fields["preset"] == "command":
        raw["command"] = fields["command"]
    raw.update({k: fields[k] for k in SETTINGS if fields[k]})
    agents_file.add(fields["name"].lower(), raw, template)


def _field(body: Mapping[str, Any], key: str) -> str:
    value = body.get(key) or ""
    if not isinstance(value, str) or len(value) > 1000 or CONTROL.search(value):
        raise UsageError(f"{key}: one line of text, please")
    return value.strip()


def where() -> dict[str, str]:
    return {"file": _short(config_path()), "folder": _short(Path.cwd())}


def _short(path: Path) -> str:
    """As people write it: ~ for your own folder."""
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except (ValueError, RuntimeError):  # elsewhere, or a user without a home
        return str(path)
