"""The "hail" logo in `hail tui`: shimmering when there is no thread yet, dim and still behind the threads.

Pure functions: ``frame(step)`` returns the logo as rich Text with a band of light that sweeps
diagonally across it; the app calls it on a timer. ``behind`` gives the still one, line by line. No Textual here.
"""

from __future__ import annotations

from rich.text import Text

LOGO = (
    r" _           _ _ ",
    r"| |__   __ _(_) |",
    r"| '_ \ / _` | | |",
    r"| | | | (_| | | |",
    r"|_| |_|\__,_|_|_|",
)
TAGLINE = "threads between your agents"
# names, not codes: each one is the colour the terminal itself gives to that name
BASE = "magenta"  # resting colour of the letters
GLOW = ("bright_white", "bright_magenta", "bright_magenta")  # centre of the band outwards
DIM = "bright_black"  # behind the threads: seen, never read before them
MARGIN = 1  # blank lines kept above and below it
BAND = len(GLOW)
WIDTH = max(len(line) for line in LOGO)
PERIOD = WIDTH + len(LOGO) + 2 * BAND + 12  # sweep across, then a short rest before the next pass


def _colour(col: int, row: int, step: int) -> str:
    head = step % PERIOD - BAND  # where the band is on this frame (it starts off the left edge)
    distance = abs(col + row - head)
    return GLOW[distance] if distance < BAND else BASE


def frame(step: int) -> Text:
    """The logo and its tagline for animation step ``step`` (any int; the sweep repeats)."""
    out = Text(justify="center")
    for row, line in enumerate(LOGO):
        for col, char in enumerate(line.ljust(WIDTH)):
            out.append(char, style="" if char == " " else f"bold {_colour(col, row, step)}")
        out.append("\n")
    out.append("\n" + TAGLINE, style="dim")
    return out


def behind(y: int, used: int, width: int, height: int) -> tuple[int, str] | None:
    """(column, letters) of the still logo on line ``y`` of a zone whose first ``used`` lines hold text.

    It sits in the middle of the empty lines. None: nothing on this line, or not enough room for the whole logo.
    """
    free = height - used
    if free < len(LOGO) + 2 * MARGIN or width < WIDTH:
        return None
    row = y - used - (free - len(LOGO)) // 2
    return ((width - WIDTH) // 2, LOGO[row]) if 0 <= row < len(LOGO) else None
