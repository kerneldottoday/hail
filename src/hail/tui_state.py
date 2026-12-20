"""Marks, rows and small decisions for `hail tui`, kept out of the screen code. Pure functions."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence

from rich.cells import cell_len, set_cell_size
from rich.text import Text

from . import board
from .board import AGENT_PREFIX, ThreadRow

UNREAD = "●"
PICKED = "┃"
DOT = "●"  # reachability: green = reachable, red = not
UNKNOWN = "○"  # not checked yet
BUSY = "⟳"
MARKS = {  # where a thread stands: (mark, style)
    board.RUNNING: (BUSY, "yellow"),
    board.DONE: ("✓", "green"),
    board.FAILED: ("✗", "red"),
    board.UNSURE: ("?", "yellow"),
    board.IDLE: ("·", "dim"),
}
LABELS = {board.ALL: "All", board.RUNNING: "Running", board.CHECK: "To check", board.STOPPED: "Stopped"}
STATES = (board.RUNNING, board.CHECK, board.STOPPED)  # the views below the agents
RAIL_MIN, RAIL_MAX = 17, 24
NAMES_MAX = 14
AGES = ((60, "s"), (60, "m"), (24, "h"), (7, "d"))

Seen = Mapping[str, int]  # thread -> agent message count when last seen


# unread ------------------------------------------------------------------------------------------


def mark_seen(seen: Seen, rows: Sequence[ThreadRow], current: str | None, since: float) -> dict[str, int]:
    """New memory after a refresh: the open thread is seen, and so is what came before ``since`` (the start).

    A thread met for the first time later on (through a search, say) is news only if an agent wrote in it since.
    """
    met = {r.thread: 0 if r.others_ts > since else r.from_others for r in rows if r.thread not in seen}
    opened = {r.thread: r.from_others for r in rows if r.thread == current}
    return {**seen, **met, **opened}


def is_unread(row: ThreadRow, seen: Seen) -> bool:
    return row.from_others > seen.get(row.thread, 0)


# left column ----------------------------------------------------------------------------------------


def rail(agents: Sequence[str], rows: Sequence[ThreadRow], now: float, picked: str) -> tuple[tuple[str, int], ...]:
    """(view, count) from top to bottom. A state with no thread in it is left out, unless it is the picked one."""
    states = tuple((k, sum(board.in_view(r, k, now) for r in rows)) for k in STATES)
    return (
        (board.ALL, 0),
        *((AGENT_PREFIX + name, 0) for name in agents),
        *((key, count) for key, count in states if count or key == picked),
    )


def rail_width(agents: Sequence[str]) -> int:
    longest = max((cell_len(name) for name in agents), default=0)
    return max(RAIL_MIN, min(RAIL_MAX, longest + 6))


def rail_line(key: str, count: int, picked: bool, reach: bool | None, busy: bool, width: int) -> Text:
    """One line of the left column: the bar on the picked view, its name, then a count or a reachability dot."""
    agent = key.startswith(AGENT_PREFIX)
    name = key[len(AGENT_PREFIX) :] if agent else LABELS[key] + (f" ({count})" if count else "")
    line = Text(f"{PICKED} " if picked else "  ", style="bold" if picked else "")
    line.append(set_cell_size(name, width - (5 if agent else 2)))
    if agent:
        line.append(BUSY if busy else " ", "yellow")
        dot, style = (UNKNOWN, "dim") if reach is None else (DOT, "green" if reach else "red")
        line.append(f" {dot}", style)
    return line


# list of threads --------------------------------------------------------------------------------------


def age(seconds: float) -> str:
    """12s, 7m, 3h, 2d, 5w."""
    value = max(0, int(seconds))
    for size, unit in AGES:
        if value < size:
            return f"{value}{unit}"
        value //= size
    return f"{value}w"


def names_width(rows: Sequence[ThreadRow]) -> int:
    return min(NAMES_MAX, max((cell_len(", ".join(r.agents)) for r in rows), default=0))


def thread_line(row: ThreadRow, seen: Seen, now: float, width: int, names: int) -> Text:
    """One thread on one line: unread dot, state, agents, what was asked, how long ago."""
    mark, style = MARKS[row.state]
    when = age(now - row.last_ts).rjust(4)
    unread = is_unread(row, seen)
    tail = " stopped" if row.stopped else ""
    room = max(1, width - names - len(tail) - len(when) - 7)
    line = Text().append(f"{UNREAD if unread else ' '} ", "green")  # a style given to Text() colours the whole line
    line.append(f"{mark} ", style)
    line.append(_fit(", ".join(row.agents), names) + "  ", "bold" if unread else "dim")
    line.append(_fit(row.title or "(no text)", room), "bold" if unread else "")
    line.append(tail, "yellow")
    line.append(f" {when}", "dim")
    return line


def _fit(text: str, width: int) -> str:
    """Exactly ``width`` cells: padded, or cut with an ellipsis."""
    cut = set_cell_size(text, width)
    return cut if cut.rstrip() == text.rstrip() or width < 2 else set_cell_size(text, width - 1) + "…"


# open thread -------------------------------------------------------------------------------------------


def message_head(line: board.Line, now: float) -> Text:
    """Who wrote and when. What an agent wrote is indented under it, so it can never look like one of these."""
    same_day = time.localtime(line.ts)[:3] == time.localtime(now)[:3]
    when = time.strftime("%H:%M" if same_day else "%d %b %H:%M", time.localtime(line.ts))
    mark, style = {"error": MARKS[board.FAILED], "refused": MARKS[board.FAILED]}.get(line.kind, ("", ""))
    if line.kind == "uncertain":
        mark, style = MARKS[board.UNSURE]
    head = Text().append(f"{mark} " if mark else "", style)
    head.append(line.who, style or ("bold cyan" if line.untrusted else "bold"))
    extra = f" · {line.kind}" if line.kind in ("refused", "uncertain", "human", "council") else ""
    advice = " · advice" if line.mode == "advice" and line.hop > 1 else ""
    return head.append(f" · {when}{extra}{advice}", "dim")


def thread_note(row: ThreadRow | None) -> tuple[str, str]:
    """(text, style) under the open thread: what it is waiting for, or why no answer came."""
    if row is None:
        return ("", "")
    if row.state == board.RUNNING:
        return (f"{BUSY} {', '.join(row.agents) or 'the agent'} is working: the answer will appear here", "yellow")
    if row.stopped:
        return ("stopped: agents cannot use this thread (s on the thread to resume it)", "yellow")
    mark, style = MARKS[row.state]
    return (f"{mark} {row.note}", style) if row.note else ("", "")


# who a message goes to ------------------------------------------------------------------------------------


def address(text: str, default: str | None) -> tuple[str | None, str]:
    """(agent, message): ``@name message`` picks the agent, anything else goes to ``default``."""
    message = text.strip()
    if not message.startswith("@"):
        return default, message
    name, _, rest = message[1:].partition(" ")
    return name, rest.strip()
