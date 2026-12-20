"""`hail tui`: selecting text in a thread with the mouse, and copying it."""

import pytest

pytest.importorskip("textual")

from rich.console import Console  # noqa: E402
from textual.geometry import Offset  # noqa: E402
from textual.selection import Selection  # noqa: E402
from tui_helpers import CONFIG, board, drive, place, status  # noqa: E402

from hail.store import default_store  # noqa: E402
from hail.tui_log import Log, fold, selected  # noqa: E402

LONG = "run this: " + " ".join(f"--option-{i}=value" for i in range(12))


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "which command?")
    store.add("t-a", 1, "hermes", "user", "reply", "action", f"{LONG}\n\n    日本 then this")
    return store


async def drag(pilot, start, end):
    """From one (column, line) of the thread to another, button held."""
    await pilot.mouse_down(Log, offset=start)
    await pilot.hover(Log, offset=end)
    await pilot.mouse_up(Log, offset=end)
    await pilot.pause()


def selecting(app, start, end, *keys):
    async def steps(pilot):
        await pilot.press("up", "enter")
        await pilot.pause()
        await drag(pilot, start, end)
        told = status(app)
        await pilot.press(*keys)
        await pilot.pause()
        return told, app.clipboard, status(app), place(app)

    return drive(app, steps)


def row_of(app, text):
    return next(i for i, line in enumerate(app.query_one(Log).shown) if text in line.text)


def test_dragging_selects_and_ctrl_c_copies(journal):
    told, copied, after_copy, where = selecting(board(journal), (2, 1), (6, 1), "ctrl+c")
    assert "ctrl+c" in told and copied.startswith("whic") and len(copied) <= 5
    assert after_copy == "copied" and where == "Box"  # what is typed next still goes to the box


def test_a_long_line_is_copied_in_one_piece_without_the_indent(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("up", "enter")
        await pilot.pause()
        first, last = row_of(app, "run this"), row_of(app, "option-11")
        assert last > first  # the screen did fold it
        await drag(pilot, (0, first), (70, last))
        await pilot.press("ctrl+c")
        return app.clipboard

    assert drive(app, steps) == LONG


def test_the_selected_letters_are_shown_selected(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("up", "enter")
        await pilot.pause()
        line = row_of(app, "日本")
        await drag(pilot, (6, line), (20, line))
        picked = app.screen.get_component_rich_style("screen--selection").bgcolor
        strip = app.query_one(Log).render_line(line)
        return "".join(s.text for s in strip if s.style and s.style.bgcolor == picked), strip.text.rstrip()

    shown, whole = drive(app, steps)
    assert shown.startswith("日本 then") and whole == "      日本 then this"  # wide letters do not shift it


def test_a_new_message_keeps_the_selection_and_leaving_the_thread_drops_it(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("up", "enter")
        await pilot.pause()
        await drag(pilot, (2, 1), (6, 1))
        journal.add("t-a", 2, "hermes", "user", "reply", "action", "one more thing")
        app.action_reload()
        await pilot.pause()
        kept = app.screen.get_selected_text()
        await pilot.press("escape")
        await pilot.pause()
        return kept, app.screen.get_selected_text()

    kept, left = drive(app, steps)
    assert kept.startswith("whic") and left is None


# the pure part ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "",
        "one",
        LONG,
        "a\n\nb",
        "x" * 95,
        "word " * 30 + "end",
        "  if a:\n      return b",
        "日本" * 30,
        "a" + " " * 60 + "b",
    ],
)
@pytest.mark.parametrize("width", [3, 20, 40])
def test_what_is_folded_is_copied_as_it_was_written(text, width):
    lines = fold(text, width, Console(width=80))
    assert selected(lines, Selection(None, None)) == text
    assert all(line.text.startswith("  ") for line in lines)


def test_part_of_the_lines():
    lines = fold("alpha\nbeta\ngamma", 40, Console(width=80))
    assert selected(lines, Selection(Offset(4, 0), Offset(4, 2))) == "pha\nbeta\nga"
    assert selected(lines, Selection(Offset(0, 1), Offset(1, 1))) == ""  # only the indent
    assert selected(lines, Selection(Offset(3, 1), None)) == "eta\ngamma"
