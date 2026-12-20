"""The open thread of `hail tui`: who wrote what, and its text to select and copy."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any, NamedTuple

from rich.cells import cell_len
from rich.console import Console
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.selection import Selection
from textual.strip import Strip
from textual.widgets import RichLog

from . import board, tui_state
from .tui_views import with_logo

MIN_WIDTH = 20
INDENT = "  "


class Line(NamedTuple):
    """One line on screen."""

    text: str
    indent: int = 0  # cells in front that are ours, not the message's
    gap: str = "\n"  # what stands between the line before and this one: not a line break when the screen made the fold


class Log(RichLog):
    """The open thread. Agent text is plain text, indented under the line that says who wrote it."""

    BINDINGS = [("j", "scroll_down", "Down"), ("k", "scroll_up", "Up"), ("left,h", "app.focus_rail", "Agents")]
    FOCUS_ON_CLICK = False  # the mouse selects text here: what is typed next still goes to the box

    def __init__(self) -> None:
        # min_width: wrap to the zone, not to RichLog's default 78 columns
        super().__init__(id="log", wrap=True, markup=False, highlight=False, min_width=MIN_WIDTH)
        self.last_id = 0
        self.shown: list[Line] = []

    def restart(self) -> None:
        self.clear()
        self.last_id, self.shown = 0, []
        if self.is_attached and self.text_selection:
            self.screen.clear_selection()

    def add(self, lines: Sequence[board.Line], width: int) -> None:
        now = time.time()
        for line in lines:
            head = tui_state.message_head(line, now)
            head.truncate(width, overflow="ellipsis")
            self._put(head, Line(head.plain), width)
            for row in fold(line.text.strip(), width, self.app.console):
                self._put(Text(row.text), row, width)
            self._put(Text(), Line(""), width)
            self.last_id = line.id

    def _put(self, drawn: Text, line: Line, width: int) -> None:
        self.write(drawn, width=width)
        self.shown.append(line)

    def scroll_end(self, *args: Any, **options: Any) -> None:
        """Forced: Textual drops a scroll asked while the scrollbar is not there yet, so a thread stayed at its top."""
        super().scroll_end(*args, **{**options, "force": True})

    def render_line(self, y: int) -> Strip:
        line, index = super().render_line(y), self.scroll_offset.y + y
        if index >= len(self.shown):
            return with_logo(line, y, len(self.shown), self.size.height)
        span = self.text_selection.get_span(index) if self.text_selection else None
        if span is not None:
            line = _painted(
                line, self.shown[index].text, span, self.screen.get_component_rich_style("screen--selection")
            )
        return line.apply_offsets(self.scroll_offset.x, index)  # tells Textual which letter is under the mouse

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        return selected(self.shown, selection), "\n"


def fold(text: str, width: int, console: Console) -> list[Line]:
    """The lines of a message on screen, indented. Each remembers how to be joined again to the one before."""
    body = Text(text)
    body.expand_tabs(8)
    out: list[Line] = []
    for line in body.split("\n", allow_blank=True):
        end = 0
        for number, piece in enumerate(line.wrap(console, max(2, width - len(INDENT))) or [Text()]):
            start = max(end, line.plain.find(piece.plain, end))  # never fails on a piece the fold altered
            gap = line.plain[end:start] if number else "\n"
            out.append(Line(INDENT + piece.plain, len(INDENT), gap))
            end = start + len(piece.plain)
    return out


def selected(lines: Sequence[Line], selection: Selection) -> str:
    """The text under the selection as it was written: without our indent, and without the folds of the screen."""
    first, left = selection.start.transpose if selection.start else (0, 0)
    last, right = selection.end.transpose if selection.end else (len(lines), None)
    out = ""
    for index, line in enumerate(lines[first : last + 1], first):
        start = max(line.indent, left if index == first else 0)
        out += (line.gap if index > first else "") + line.text[start : right if index == last else None]
    return out


def _painted(line: Strip, text: str, span: tuple[int, int], style: Style) -> Strip:
    """The line with the letters of ``span`` in the colours of the selection (-1 = to its end)."""
    start, end = span
    left, right = cell_len(text[:start]), cell_len(text if end == -1 else text[:end])
    middle = [Segment(s.text, (s.style or Style()) + style) for s in line.crop(left, right)]
    return Strip.join([line.crop(0, left), Strip(middle), line.crop(right)])
