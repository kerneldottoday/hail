"""Rows, marks and small decisions of hail tui: pure functions."""

import pytest

from hail import board, tui_keys, tui_state
from hail.board import ThreadRow

NOW = 1_800_000_000.0


def row(thread="a", others=0, title="a question", agents=("hermes",), state=board.DONE, ago=10.0, **more):
    return ThreadRow(thread, title, agents, state, NOW - ago, from_others=others, **more)


# unread


def test_what_came_before_the_start_is_seen_then_news_is_unread():
    seen = tui_state.mark_seen({}, (row("a", 2, others_ts=NOW - 5),), None, since=NOW)
    assert seen == {"a": 2} and not tui_state.is_unread(row("a", 2), seen)
    assert tui_state.is_unread(row("a", 3), seen)


def test_an_old_thread_met_later_is_not_news():
    """Threads brought back by a search, or pushed out of the list and back, used to light up again."""
    seen = tui_state.mark_seen({"a": 1}, (row("old", 4, others_ts=NOW - 999),), None, since=NOW)
    assert seen == {"a": 1, "old": 4}  # "a" is off the list: still remembered
    fresh = tui_state.mark_seen(seen, (row("new", 1, others_ts=NOW + 5),), None, since=NOW)
    assert tui_state.is_unread(row("new", 1), fresh)


def test_the_open_thread_is_always_seen():
    assert tui_state.mark_seen({"a": 1}, (row("a", 5),), "a", since=0.0) == {"a": 5}


# left column


def test_the_rail_shows_a_state_only_when_a_thread_is_in_it():
    rows = (row(state=board.RUNNING), row("b", state=board.FAILED), row("c", state=board.UNSURE))
    assert tui_state.rail(("hermes", "pi"), rows, NOW, board.ALL) == (
        ("all", 0),
        ("agent:hermes", 0),
        ("agent:pi", 0),
        ("running", 1),
        ("check", 2),
    )
    assert tui_state.rail((), (), NOW, board.RUNNING) == (("all", 0), ("running", 0))  # picked: it stays


def test_rail_lines_fit_the_column():
    width = tui_state.rail_width(("hermes", "a-very-long-agent-name-indeed"))
    assert width == tui_state.RAIL_MAX
    line = tui_state.rail_line("agent:a-very-long-agent-name-indeed", 0, True, True, True, width)
    assert line.cell_len == width and line.plain.startswith(tui_state.PICKED) and line.plain.endswith("⟳ ●")
    small = tui_state.rail_width(("pi",))
    assert "To check (200)" in tui_state.rail_line(board.CHECK, 200, False, None, False, small).plain
    assert tui_state.rail_line("agent:pi", 0, False, None, False, small).plain.endswith(tui_state.UNKNOWN)


# list


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [(-3, "0s"), (12, "12s"), (61, "1m"), (7200, "2h"), (86400 * 2, "2d"), (86400 * 40, "5w")],
)
def test_age(seconds, shown):
    assert tui_state.age(seconds) == shown


@pytest.mark.parametrize("title", ["short", "x" * 300, "日本語のとても長い質問" * 20, "", "deux\tmots"])
@pytest.mark.parametrize("width", [40, 79])
def test_a_thread_is_exactly_one_line(title, width):
    line = tui_state.thread_line(row(title=title, agents=("hermes", "openclaw")), {}, NOW, width, 14)
    assert line.cell_len == width and "\n" not in line.plain


def test_a_mark_colours_itself_not_the_whole_line():
    lines = (
        tui_state.thread_line(row(others=1), {}, NOW, 60, 6),
        tui_state.message_head(board.Line(1, NOW, 1, "error", "hermes", "action", "x", True), NOW),
    )
    assert all(str(line.style) == "" for line in lines)


def test_a_thread_line_says_where_it_stands():
    def shown(**more):
        return tui_state.thread_line(row(**more), {"a": 0}, NOW, 60, 6).plain

    assert shown().startswith("  ✓ hermes  a question") and shown().endswith(" 10s")
    assert shown(state=board.FAILED).startswith("  ✗") and shown(state=board.UNSURE).startswith("  ?")
    assert shown(state=board.RUNNING).startswith("  ⟳") and shown(others=1).startswith("● ✓")
    assert "stopped" in shown(stopped=True)


# open thread


def test_message_heads():
    def head(kind="reply", hop=1, mode="action", ts=NOW):
        return tui_state.message_head(board.Line(1, ts, hop, kind, "hermes", mode, "x", True), NOW).plain

    assert head().startswith("hermes · ") and head("error").startswith("✗ hermes")
    assert head("uncertain").startswith("? hermes") and "uncertain" in head("uncertain")
    assert "advice" in head(hop=2, mode="advice") and "advice" not in head(hop=1, mode="advice")
    assert len(head(ts=NOW - 3 * 86400)) > len(head())  # another day: the date is shown


def test_the_note_under_a_thread():
    assert tui_state.thread_note(None) == ("", "") and tui_state.thread_note(row()) == ("", "")
    assert "hermes is working" in tui_state.thread_note(row(state=board.RUNNING))[0]
    assert tui_state.thread_note(row(state=board.UNSURE, note="worker died"))[0] == "? worker died"
    assert "stopped" in tui_state.thread_note(row(stopped=True))[0]


# who a message goes to


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  is it up? ", ("hermes", "is it up?")),
        ("@claude review  this", ("claude", "review  this")),
        ("@claude", ("claude", "")),
        ("mail me @claude", ("hermes", "mail me @claude")),
        ("claude is down?", ("hermes", "claude is down?")),  # a name without @ is just a word
    ],
)
def test_address(text, expected):
    assert tui_state.address(text, "hermes") == expected


# keys


def test_every_hint_fits_on_80_columns_and_help_lists_the_keys():
    assert all(tui_keys.hint_line(context).cell_len <= 78 for context in tui_keys.HINTS)
    text = tui_keys.help_text().plain
    assert all(word in text for word in ("Reply", "Search", "Stop", "Uncertain", "Quit"))
