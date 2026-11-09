"""Marks and small decisions for `hail tui`, kept out of the screen code. Pure functions.

Unread: only messages you did not write count (a question you sent from another terminal is not "news"),
and the memory is kept to the threads on screen plus the open one, so it never grows over a long session.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .board import AGENT_PREFIX, ThreadRow

UNREAD = "●"
BUSY = "⟳"  # an agent is working on an ask (in a thread: the thread waits for it)
STOP = "STOP"
UP = "●"  # reachability dot: green = reachable, red = not
UNKNOWN = "·"  # not probed yet

Seen = Mapping[str, int]  # thread -> agent message count when last seen


def mark_seen(seen: Seen, rows: Sequence[ThreadRow], current: str | None, first: bool) -> dict[str, int]:
    """New memory after a refresh: the first load sees everything; the open thread is always seen."""
    on_screen = {r.thread for r in rows} | ({current} if current else set())
    start = {r.thread: r.from_others for r in rows} if first else {}
    opened = {r.thread: r.from_others for r in rows if r.thread == current}
    merged = {**start, **seen, **opened}
    return {thread: count for thread, count in merged.items() if thread in on_screen}


def is_unread(row: ThreadRow, seen: Seen) -> bool:
    return row.from_others > seen.get(row.thread, 0)


def flag(row: ThreadRow, seen: Seen) -> str:
    """The last cell of a thread row: the unread dot, the busy mark, STOP, in that order."""
    parts = (UNREAD if is_unread(row, seen) else "", BUSY if row.waiting else "", STOP if row.stopped else "")
    return " ".join(part for part in parts if part)


def agent_mark(reachable: bool | None, busy: bool) -> tuple[str, str]:
    """(text, style) next to an agent: its reachability dot, then the busy mark while it works."""
    if reachable is None:
        dot, style = UNKNOWN, "dim"
    else:
        dot, style = UP, "green" if reachable else "red"
    return (f"{dot} {BUSY}" if busy else dot, style)


def new_target(text: str, folder: str, agents: Sequence[str]) -> tuple[str, str] | None:
    """(agent, message) for a new thread typed in the TUI, or None when no configured agent is named.

    In a configured agent's folder the whole text goes to that agent; elsewhere (including the folder of an
    agent only seen in the journal) the first word names the agent.
    """
    message = text.strip()
    agent = folder[len(AGENT_PREFIX) :] if folder.startswith(AGENT_PREFIX) else ""
    if agent and agent in agents:
        return (agent, message) if message else None
    first, _, rest = message.partition(" ")
    if first not in agents or not rest.strip():
        return None
    return (first, rest.strip())
