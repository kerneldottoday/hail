"""`@` in the box of `hail tui`: the list of agents to pick from, narrowed by what is typed."""

from __future__ import annotations

from collections.abc import Mapping

from rich.text import Text

from .config import Agent
from .tui_state import DOT, UNKNOWN
from .tui_views import Lines


class Names(Lines):
    """The agents on offer, above the line. The box keeps the focus: it hands the arrows over while this is open."""

    can_focus = False


def name_part(text: str, cursor: int) -> str | None:
    """What is typed of the name, up to the cursor; None when the cursor is not in a name."""
    before = text[:cursor]
    return before[1:] if before.startswith("@") and " " not in before else None


def matches(part: str, agents: Mapping[str, Agent]) -> tuple[str, ...]:
    """The agents this can mean, by name or alias: those that start with it, then those that contain it."""
    wanted = part.casefold()
    called = {name: tuple(n.casefold() for n in (name, *agent.aliases)) for name, agent in agents.items()}
    first = tuple(name for name, names in called.items() if any(n.startswith(wanted) for n in names))
    return first + tuple(
        name for name, names in called.items() if name not in first and any(wanted in n for n in names)
    )


def complete(text: str, cursor: int, name: str) -> str:
    """The text with the whole name in front. An `@` put before a message already typed leaves the message alone."""
    word = text[1:].partition(" ")[0]
    rest = text[1 + len(word) :] if word.casefold() in name.casefold() else text[cursor:]
    return f"@{name} {rest.lstrip()}"


def name_line(name: str, aliases: tuple[str, ...], reach: bool | None) -> Text:
    dot, style = (UNKNOWN, "dim") if reach is None else (DOT, "green" if reach else "red")
    line = Text(no_wrap=True, overflow="ellipsis").append(f"{dot} ", style).append(name)
    return line.append(f"  {', '.join(aliases)}", "dim") if aliases else line
