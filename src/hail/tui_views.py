"""The zones of `hail tui`: the box, the left column, the threads, the open one, the agents, the keys."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.theme import BUILTIN_THEMES
from textual.widgets import DataTable, Input, OptionList, Static
from textual.widgets.option_list import Option

from . import board, tui_keys, tui_logo

Row = tuple[str, Text]  # (id, line)
# the sixteen colours of the terminal hail runs in, on its own background
_ANSI = BUILTIN_THEMES["ansi-dark"]
_SELECTED = {"selection-background": "ansi_bright_black", "selection-foreground": "ansi_bright_white"}
THEME = replace(
    _ANSI,
    name="terminal",
    primary="ansi_magenta",
    accent="ansi_magenta",
    variables={**_ANSI.variables, **{f"{zone}-{k}": v for zone in ("screen", "input") for k, v in _SELECTED.items()}},
)
CSS = """
#top { height: 1; margin: 0 1; }
#name { width: auto; color: $accent; text-style: bold; }
#status { width: 1fr; text-align: right; color: $text-muted; }
#status.wrong { color: $warning; }
#body { height: 1fr; }
Rail, Threads { border: none; padding: 0; background: transparent; height: 1fr; scrollbar-size-vertical: 1; }
Rail:focus, Threads:focus { border: none; background-tint: transparent; }
Rail { margin: 1 1 0 1; }
Threads { scrollbar-gutter: stable; }
Rail > .option-list--option-highlighted { background: transparent; color: $text; }
Rail:focus > .option-list--option-highlighted { background: transparent; color: $accent; }
Threads > .option-list--option-highlighted { background: transparent; color: $text; }
Threads:focus > .option-list--option-highlighted { background: ansi_bright_black; color: ansi_bright_white; }
#ask, #content { border: round ansi_bright_black; border-title-color: ansi_default; padding: 0 1; }
#ask:focus-within, #content:focus-within { border: round $accent; border-title-color: $accent; }
#ask { dock: bottom; height: auto; }
#line { height: 1; }
#line > Static { width: 2; color: $accent; }
Box, Box:focus { border: none; padding: 0; height: 1; width: 1fr; background: transparent; }
Box > .input--cursor { background: ansi_default; color: ansi_default; text-style: reverse; }
Names { display: none; height: auto; max-height: 6; margin: 0 0 0 2; border: none; padding: 0; }
Names { background: transparent; scrollbar-size-vertical: 1; }
Names > .option-list--option-highlighted { background: ansi_bright_black; color: ansi_bright_white; }
#content { height: 1fr; }
#log { background: transparent; overflow-y: auto; scrollbar-size-vertical: 1; }
Threads, Names, #log { scrollbar-background: ansi_default; scrollbar-color: ansi_bright_black; }
Agents { background: transparent; }
#note { height: auto; }
#empty { width: 1fr; height: 1fr; content-align: center middle; text-align: center; color: $text-muted; }
#hints { height: 1; margin: 0 1; }
"""


def with_logo(line: Strip, y: int, used: int, height: int) -> Strip:
    """This line of a zone, with its part of the logo when the zone is empty there."""
    found = tui_logo.behind(y, used, line.cell_length, height)
    if found is None:
        return line
    column, letters = found
    blank = next((s.style for s in line if s.style), Style())
    logo = Strip([Segment(letters, blank + Style(color=tui_logo.DIM))])
    return Strip.join([line.crop(0, column), logo, line.crop(column + logo.cell_length)])


class Box(Input):
    """The bottom line, where everything is typed. The arrows leave it: up and down always, left at its start."""

    BINDINGS = [("down", "app.box_down", "Down"), ("up", "app.box_up", "Up"), ("tab", "app.box_tab", "Pick")]

    def action_cursor_left(self, select: bool = False) -> None:
        if self.cursor_position == 0 and not select:
            self.app.query_one(Rail).focus()
        else:
            super().action_cursor_left(select)


class Lines(OptionList):
    """One-line rows that can be refreshed without moving the cursor."""

    BINDINGS = [("j", "cursor_down", "Down"), ("k", "cursor_up", "Up")]
    ids: tuple[str | None, ...] = ()

    def fill(self, rows: Sequence[Row | None], picked: str | None) -> None:
        """Show these rows (None = a blank line), with the cursor on ``picked``, or on the first one."""
        ids = tuple(r[0] if r else None for r in rows)
        if ids == self.ids:
            for index, row in enumerate(rows):
                if row and self.get_option_at_index(index).prompt != row[1]:
                    self.replace_option_prompt_at_index(index, row[1])
        else:
            self.ids = ids
            self.set_options([Option(r[1], id=r[0]) if r else Option(" ", disabled=True) for r in rows])
        target = ids.index(picked) if picked in ids else (0 if ids else None)
        if self.highlighted != target:
            self.highlighted = target

    def pick(self, key: str) -> None:
        if key in self.ids:
            self.highlighted = self.ids.index(key)

    @property
    def picked(self) -> str | None:
        return None if self.highlighted is None else self.ids[self.highlighted]


class Rail(Lines):
    """Left column: the threads to show, and the agent to write to."""

    BINDINGS = [("right,l", "app.focus_content", "Threads")]


class Threads(Lines):
    BINDINGS = [("left,h", "app.focus_rail", "Agents")]

    def render_line(self, y: int) -> Strip:
        return with_logo(super().render_line(y), y, self.option_count, self.size.height)

    def action_cursor_up(self) -> None:
        self._move_or_leave(0, super().action_cursor_up)

    def action_cursor_down(self) -> None:
        self._move_or_leave(self.option_count - 1, super().action_cursor_down)

    def _move_or_leave(self, edge: int, move: Callable[[], None]) -> None:
        """Past either end of the list: the box."""
        if self.highlighted in (None, edge):
            self.app.query_one(Box).focus()
        else:
            move()


class Label(Static):
    """Text of the screen itself: left out when the mouse selects."""

    ALLOW_SELECT = False


class Agents(DataTable[Text]):
    """The agents in detail: kind, place, read-only mode, calls today."""

    def on_mount(self) -> None:
        self.cursor_type = "row"
        self.add_columns("agent", "preset", "where", "advice", "today", "skills")

    def fill(self, rows: Sequence[board.AgentRow]) -> None:
        keep = self.cursor_row
        self.clear()
        for a in rows:
            today = f"{a.calls_today}/{a.daily_cap}" if a.daily_cap else str(a.calls_today)
            advice = "enforced" if a.advice_enforced else "by prompt"
            self.add_row(*(Text(c) for c in (a.name, a.preset, a.where, advice, today, a.skills)))
        self.move_cursor(row=min(keep, max(0, len(rows) - 1)))


class KeysScreen(ModalScreen[None]):
    """Every key, on top of the screen."""

    BINDINGS = [("escape,question_mark,f1,q,enter", "dismiss", "Close")]
    CSS = """
    KeysScreen { align: center middle; }
    #help { width: 50; max-height: 90%; height: auto; border: round $accent; border-title-color: $accent;
            background: $surface; padding: 0 1; scrollbar-size-vertical: 1;
            scrollbar-background: ansi_default; scrollbar-color: ansi_bright_black; }
    """

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help") as box:
            box.border_title = "Keys"
            yield Static(tui_keys.help_text())
