"""`hail tui`: what the screen shows and how one moves in it (skipped when Textual is not installed)."""

import pytest

pytest.importorskip("textual")

from textual.widgets import Static  # noqa: E402
from tui_helpers import CONFIG, Rail, after, board, drive, lines, log_text, place, titles, typed  # noqa: E402

from hail import board as data  # noqa: E402
from hail import tui_logo  # noqa: E402
from hail.store import default_store  # noqa: E402
from hail.tui_log import Log  # noqa: E402
from hail.tui_views import Box, KeysScreen, Threads  # noqa: E402


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "is the scraper up?")
    store.add("t-a", 1, "hermes", "user", "reply", "action", "yes [bold]really[/bold]")
    store.add("t-b", 1, "user", "claude", "ask", "action", "review this")
    return store


# opening ------------------------------------------------------------------------------------------------


def test_it_opens_on_the_box_addressed_to_the_agent_asked_last(journal):
    app = board(journal)
    shown = after(app, look=lambda: (place(app), titles(app), lines(app)))
    assert shown[:2] == ("Box", ("Ask claude", "Latest (2)"))
    assert [line[:10] for line in shown[2]] == ["⟳ claude  ", "✓ hermes  "]  # newest first


def test_an_empty_journal_shows_the_logo_and_no_agent_says_what_to_do(agents_file):
    agents_file("")
    app = board(default_store())

    async def steps(pilot):
        before = app._step
        await pilot.pause(0.3)
        return titles(app)[0], str(app.query_one("#empty", Static).render()), app._step > before

    title, middle, moves = drive(app, steps)
    assert "hail add" in title and tui_logo.TAGLINE in middle and moves


def test_the_logo_rests_once_there_are_threads(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.pause(0.3)
        return app._step

    assert drive(app, steps) == 0


def test_it_also_works_in_a_small_terminal(journal):
    app = board(journal)
    assert after(app, "down", "enter", look=lambda: app.current, size=(40, 10)) == "t-b"


# moving ---------------------------------------------------------------------------------------------------


def test_arrows_go_from_the_box_to_the_threads_and_back(journal):
    app = board(journal)
    places = []
    for keys in (
        ["up"],
        ["up", "down", "down"],
        ["up", "up"],
        ["left"],
        ["left", "right"],
        ["up", "left"],
        ["tab"],
        ["tab", "tab"],
    ):
        app = board(journal)
        places.append(after(app, *keys, look=lambda app=app: place(app)))
    assert places == ["Threads", "Box", "Box", "Rail", "Threads", "Rail", "Rail", "Threads"]  # past either end: the box


def test_the_box_is_at_the_bottom_and_up_goes_to_the_newest_thread(journal):
    app = board(journal)
    content, box, hints = after(app, look=lambda: [app.query_one(z).region for z in ("#content", "#ask", "#hints")])
    assert content.bottom <= box.y and box.bottom <= hints.y
    app = board(journal)
    assert after(app, "up", look=lambda: app.query_one(Threads).picked) == "t-b"
    app = board(journal)
    names, line = after(app, "=@", look=lambda: [app.query_one(z).region for z in ("Names", "#line")])
    assert names.height == 2 and names.bottom == line.y  # the list opens upwards, the line does not move


def test_left_in_a_text_moves_the_cursor_not_the_focus(journal):
    app = board(journal)
    assert after(app, "=ab", "left", "=x", look=lambda: (place(app), typed(app))) == ("Box", "axb")


def test_enter_opens_a_thread_ready_for_a_reply_and_escape_goes_back_to_it_in_the_list(journal):
    app = board(journal)
    opened = after(app, "down", "down", "enter", look=lambda: (app.current, place(app), titles(app), log_text(app)))
    assert opened[:3] == ("t-a", "Box", ("Reply to hermes", "is the scraper up?"))
    assert "you → hermes" in opened[3] and "  yes [bold]really[/bold]" in opened[3]  # never read as markup
    app = board(journal)
    back = after(
        app, "down", "down", "enter", "escape", look=lambda: (app.current, place(app), app.query_one(Threads).picked)
    )
    assert back == (None, "Threads", "t-a")


def test_the_old_keys_still_work(journal):
    app = board(journal)
    assert after(app, "escape", "j", "r", look=lambda: (app.current, place(app))) == ("t-a", "Box")
    app = board(journal)
    assert after(app, "escape", "h", "l", "0", look=lambda: place(app)) == "Rail"
    app = board(journal)
    assert after(app, "down", "enter", "tab", "n", look=lambda: (app.current, place(app))) == (None, "Box")


def test_question_mark_and_f1_show_the_keys(journal):
    for keys in (["f1"], ["escape", "question_mark"]):
        app = board(journal)
        assert isinstance(after(app, *keys, look=lambda app=app: app.screen), KeysScreen)
        app = board(journal)
        assert not isinstance(after(app, *keys, "escape", look=lambda app=app: app.screen), KeysScreen)


def test_the_bottom_line_follows_the_place(journal):
    def hints(*keys):
        app = board(journal)
        return after(app, *keys, look=lambda: str(app.query_one("#hints", Static).render()))

    assert "Send" in hints() and "Threads" in hints() and "Open" in hints("down")
    assert "Write" in hints("left") and "Back" in hints("down", "enter")
    assert "Stop" in hints("down", "enter", "shift+tab") and "Cancel" in hints("escape", "slash")


def test_a_long_thread_opens_on_its_end_even_before_the_scrollbar_is_there(journal):
    """Textual refuses to scroll a zone whose scrollbar is not shown yet: one opening in ten stayed at the top."""
    journal.add("t-b", 1, "claude", "user", "reply", "action", "\n".join(f"line {i}" for i in range(80)))
    app = board(journal)

    async def steps(pilot):
        await pilot.press("down", "enter")
        await pilot.pause(0.2)
        log = app.query_one(Log)
        log.scroll_to(y=0, animate=False, force=True, immediate=True)
        log.show_vertical_scrollbar = False
        log.scroll_end(animate=False, immediate=True)
        return log.scroll_y, log.max_scroll_y

    at, end = drive(app, steps, size=(100, 20))
    assert at == end > 0


def test_arrows_in_the_box_scroll_the_open_thread(journal):
    journal.add("t-b", 1, "claude", "user", "reply", "action", "\n".join(f"line {i}" for i in range(80)))
    app = board(journal)

    async def steps(pilot):
        await pilot.press("down", "enter")
        for _ in range(100):  # the log scrolls to its end a little after it is written
            await pilot.pause(0.02)
            if app.query_one(Log).scroll_y == app.query_one(Log).max_scroll_y > 0:
                break
        bottom = app.query_one(Log).scroll_y
        await pilot.press("up", "up")
        await pilot.pause()
        return bottom, app.query_one(Log).scroll_y, place(app)

    bottom, higher, where = drive(app, steps, size=(100, 20))
    assert bottom > 0 and higher == bottom - 2 and where == "Box"


# left column -------------------------------------------------------------------------------------------------


def test_the_left_column_filters_the_threads_and_picks_who_to_ask(journal):
    journal.add("t-a", 1, "user", "hermes", "ask", "action", "and now?")
    journal.add("t-a", 1, "hermes", "user", "error", "action", "boom")
    app = board(journal)
    rail = after(app, look=lambda: lines(app, Rail))
    assert [line.split("  ")[0] for line in rail if line] == [
        "┃ All",
        "claude",
        "hermes",
        "Running (1)",
        "To check (1)",
    ]
    app = board(journal)
    shown = after(app, "left", "down", "down", look=lambda: (titles(app), len(lines(app)), place(app)))
    assert shown == (("Ask hermes", "hermes (1)"), 1, "Rail")
    app = board(journal)
    assert after(app, "left", "down", "down", "enter", look=lambda: place(app)) == "Box"
    app = board(journal)
    checked = after(app, "left", "up", look=lambda: (titles(app), lines(app)[0][:8]))
    assert checked == (("Ask hermes", "To check (1)"), "✗ hermes")  # a state picks no agent: the last one asked stays


def test_picking_a_view_closes_the_open_thread(journal):
    app = board(journal)
    assert after(app, "down", "enter", "left", "down", look=lambda: (app.current, app.view)) == (None, "agent:claude")


def test_the_picked_view_survives_refreshes(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("left", "down", "down")
        await pilot.pause()
        for i in range(3):
            journal.add(f"t-{i}", 1, "user", "hermes", "ask", "action", "more")
            app.action_reload()
            await pilot.pause()
        return app.view, app.query_one(Rail).picked, len(lines(app))

    assert drive(app, steps) == ("agent:hermes", "agent:hermes", 4)


def test_an_empty_view_says_so(journal):
    app = board(journal)
    app.view = data.STOPPED
    assert "nothing here" in after(app, look=lambda: str(app.query_one("#empty", Static).render()))


def test_the_cursor_of_the_left_column_survives_a_rebuild_under_it(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("left")
        app.query_one(Rail).action_cursor_down()  # its event is still queued...
        journal.add("t-b", 1, "claude", "user", "error", "action", "boom")
        app.action_reload()  # ...when the column changes
        await pilot.pause()
        return app.view, app.query_one(Rail).picked

    assert drive(app, steps) == ("agent:claude", "agent:claude")


def test_the_logo_shows_behind_the_threads_and_the_open_one_until_text_needs_the_room(journal):
    def drawn(zone):
        zone = app.query_one(zone)
        text = "\n".join(zone.render_line(y).text for y in range(zone.size.height))
        return [line in text for line in tui_logo.LOGO]

    app = board(journal)
    assert after(app, look=lambda: drawn(Threads)) == [True] * 5
    app = board(journal)
    assert after(app, "down", "enter", look=lambda: drawn(Log)) == [True] * 5
    for i in range(40):
        journal.add(f"t-{i}", 1, "user", "hermes", "ask", "action", f"message {i}")
    app = board(journal)
    assert after(app, look=lambda: drawn(Threads)) == [False] * 5


@pytest.mark.parametrize(
    "keys", [["=@"], ["down", "enter"], ["down", "down", "enter"], ["down", "a"], ["question_mark"]]
)
def test_every_colour_is_one_of_the_terminal(journal, keys):
    journal.add("t-c", 1, "user", "hermes", "ask", "action", "try")
    journal.add("t-c", 1, "hermes", "user", "error", "action", "no model answered")
    app = board(journal)
    assert after(app, *keys, look=lambda: own_colours(app)) == set()


def test_the_moving_logo_takes_the_colours_of_the_terminal_too(agents_file):
    agents_file("")
    app = board(default_store())
    app._step = tui_logo.BAND + 8  # the band of light is on the letters
    assert after(app, look=lambda: own_colours(app)) == set()


def test_the_text_cursor_is_seen_on_any_background(journal):
    app = board(journal)
    style = after(app, look=lambda: app.query_one(Box).get_component_rich_style("input--cursor"))
    assert style.reverse and style.color.is_default and style.bgcolor.is_default


def own_colours(app):
    """Colours given by their code on screen: there must be none, only names the terminal gives its own colour to."""
    styles = [s.style for strip in app.screen._compositor.render_strips() for s in strip if s.style]
    return {str(c) for style in styles for c in (style.color, style.bgcolor) if c and not c.is_default and c.triplet}
