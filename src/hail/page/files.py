"""The file a job had to write, for the page: what it says, wherever the agent wrote it. Shown, never run."""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple

from .. import board, copies, proof
from ..config import Agent, Config
from ..envelope import valid_thread
from ..errors import HailError, NotFound
from ..store import Store

SHOWN = 200_000  # characters
LATE = 60  # seconds: between the end of a job and the last touch to its file


class Asked(NamedTuple):
    """The file the last request of a job asked for."""

    who: str
    path: str
    since: float
    ended: float | None  # None: the agent may still be writing it


def offered(store: Store, config: Config, thread: str, state: str) -> str:
    """The name of the file this job can show, or ''. Never one hail has just said is missing."""
    asked = _asked(store, thread)
    if asked is None or state == board.RUNNING:
        return ""
    agent = config.agents.get(asked.who)
    there = copies.found(thread, asked.path, asked.since) is not None
    if not there and agent is not None:  # looking costs nothing here; on a server, it is done when you open it
        there = state in (board.DONE, board.UNSURE) if agent.is_remote else not _trouble(agent, asked)
    return _name(config, asked) if there else ""


def read(store: Store, config: Config, thread: str) -> dict[str, Any]:
    """What the file says. Not here yet (the line was cut, or it is an older job): copied now."""
    asked = _asked(store, thread) if valid_thread(thread) else None
    if asked is None:
        raise NotFound("this job had no file to write")
    place = copies.found(thread, asked.path, asked.since) or _fetch(config, thread, asked)
    try:
        with place.open("rb") as fh:
            text = _as_text(fh.read(copies.LIMIT))
    except OSError as exc:
        raise HailError(f"{place} cannot be read: {exc.strerror or exc}") from None
    return {
        "name": _name(config, asked),
        "path": str(place),
        "text": None if text is None else board.plain(text[:SHOWN]),
        "cut": text is not None and len(text) > SHOWN,
    }


def _asked(store: Store, thread: str) -> Asked | None:
    messages = store.thread(thread)
    ask = next((m for m in reversed(messages) if m.kind == "ask"), None)
    path = proof.split(ask.text)[1] if ask else ""
    if ask is None or not path:
        return None
    end = next((m for m in messages if m.id > ask.id and m.kind in ("reply", "error", "uncertain")), None)
    return Asked(ask.recipient, path, ask.ts, end.ts if end and end.kind != "uncertain" else None)


def _name(config: Config, asked: Asked) -> str:
    agent = config.agents.get(asked.who)
    return copies.safe_name(Path(asked.path).name if agent is not None and not agent.is_remote else asked.path)


def _trouble(agent: Agent, asked: Asked) -> str:
    """Why the file on the agent's machine is not the one this job wrote, or ''."""
    ended = asked.since + agent.task_timeout if asked.ended is None else asked.ended
    verdict = proof.check(agent, asked.path, asked.since, ended + LATE)
    return verdict.problem.removeprefix("the agent answered, but ")


def _fetch(config: Config, thread: str, asked: Asked) -> Path:
    agent = config.agents.get(asked.who)
    if agent is None:
        raise NotFound(f"'{asked.who}' is not in the agents file any more, so its file cannot be fetched")
    if trouble := _trouble(agent, asked):
        raise HailError(trouble)
    if not agent.is_remote:
        return Path(asked.path).expanduser()
    copy = copies.bring(agent, asked.path, thread)
    if copy.path is None:
        raise HailError(f"the file could not be copied from {agent.host}: {copy.problem}")
    return copy.path


def _as_text(raw: bytes) -> str | None:
    if b"\x00" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
