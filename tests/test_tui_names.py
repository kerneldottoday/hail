"""`hail tui`: `@` opens the list of agents under the box."""

import pytest

pytest.importorskip("textual")

from textual.widgets import Static  # noqa: E402
from tui_helpers import CONFIG, after, board, drive, lines, place, titles, typed  # noqa: E402

from hail import tui_names  # noqa: E402
from hail.config import load_config  # noqa: E402
from hail.store import default_store  # noqa: E402
from hail.tui_names import Names  # noqa: E402


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "is the scraper up?")
    store.add("t-b", 1, "user", "claude", "ask", "action", "review this")
    return store


def listed(app):
    """The names on offer, nothing when the list is closed."""
    return [line.split()[1] for line in lines(app, Names)] if app.query_one(Names).display else []


def test_at_lists_every_agent_and_letters_narrow_it(journal):
    app = board(journal)
    assert after(app, look=lambda: listed(app)) == []
    app = board(journal)
    assert after(app, "=@", look=lambda: (listed(app), place(app))) == (["claude", "hermes"], "Box")
    app = board(journal)
    assert after(app, "=@HER", look=lambda: listed(app)) == ["hermes"]
    app = board(journal)
    assert after(app, "=@zzz", look=lambda: listed(app)) == []
    app = board(journal)
    assert after(app, "=mail me @", look=lambda: listed(app)) == []  # only the first word names an agent


@pytest.mark.parametrize("key", ["enter", "tab"])
def test_arrows_choose_and_enter_or_tab_writes_the_name_without_sending(journal, key):
    sent: list = []
    app = board(journal, sent)
    shown = after(app, "=@", "down", key, look=lambda: (typed(app), titles(app)[0], listed(app), place(app)))
    assert shown == ("@hermes ", "Ask hermes", [], "Box") and sent == []
    app = board(journal, sent)
    after(app, "=@", "down", key, "=is it up?", "enter", look=lambda: None)
    assert [(a, m) for a, _, m in sent] == [("hermes", "is it up?")]


def test_the_title_follows_the_arrow(journal):
    app = board(journal)

    async def steps(pilot):
        seen = []
        for key in ("at", "down", "up", "up"):  # up from the first one: the last one
            await pilot.press(key)
            await pilot.pause()
            seen.append(titles(app)[0])
        return seen

    assert drive(app, steps) == ["Ask claude", "Ask hermes", "Ask claude", "Ask hermes"]


def test_escape_closes_the_list_and_keeps_the_text(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("at", "h", "escape")
        app.action_reload()  # the refresh every 3 seconds does not open it again
        await pilot.pause()
        closed = listed(app), typed(app), place(app)
        await pilot.press("e")
        await pilot.pause()
        return closed, listed(app)

    assert drive(app, steps) == (([], "@h", "Box"), ["hermes"])


def test_the_arrow_stays_where_it_is_when_the_screen_refreshes(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("at", "down")
        app.action_reload()
        await pilot.pause()
        return app.query_one(Names).picked

    assert drive(app, steps) == "hermes"


def test_at_in_front_of_a_message_keeps_the_message(journal):
    app = board(journal)
    assert after(app, "=check it", "home", "=@", "down", "enter", look=lambda: typed(app)) == "@hermes check it"


def test_a_click_picks_too(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("at")
        await pilot.pause()
        await pilot.click(Names, offset=(3, 1))
        await pilot.pause()
        return typed(app), place(app)

    assert drive(app, steps) == ("@hermes ", "Box")


def test_the_list_is_there_in_a_reply_but_not_in_a_search(journal):
    app = board(journal)
    assert after(app, "down", "enter", "=@", look=lambda: (listed(app), titles(app)[0])) == (
        ["claude", "hermes"],
        "Reply to claude",
    )
    app = board(journal)
    assert after(app, "escape", "slash", "=@", look=lambda: listed(app)) == []


def test_leaving_the_box_closes_the_list_and_tab_still_changes_zone_without_it(journal):
    app = board(journal)
    assert after(app, "=hello", "tab", look=lambda: place(app)) == "Threads"
    app = board(journal)
    shown = after(app, "=@h", "escape", "tab", look=lambda: (place(app), listed(app), typed(app)))
    assert shown == ("Threads", [], "@h")


def test_the_bottom_line_gives_the_keys_of_the_list(journal):
    app = board(journal)
    hints = after(app, "=@", look=lambda: str(app.query_one("#hints", Static).render()))
    assert "Choose" in hints and "Pick" in hints
    app = board(journal)
    assert "Send" in after(app, "=@", "enter", look=lambda: str(app.query_one("#hints", Static).render()))


def test_many_agents_scroll_under_the_box_in_a_small_terminal(agents_file):
    agents_file("".join(f'[agents.a{i:02}]\npreset = "claude"\n' for i in range(30)))
    app = board(default_store())
    shown = after(app, "=@", "up", look=lambda: (app.query_one(Names).picked, titles(app)[0]), size=(60, 16))
    assert shown == ("a29", "Ask a29")


# the pure part ----------------------------------------------------------------------------------------------


def test_matches_start_of_the_name_first_then_aliases_and_the_middle(agents_file):
    names = ("openclaw", "claude", "pi5claw")
    agents_file("".join(f'[agents.{n}]\npreset = "claude"\n' for n in names) + 'aliases = ["raspberry"]\n')
    agents = load_config().agents
    assert tui_names.matches("cla", agents) == ("claude", "openclaw", "pi5claw")
    assert tui_names.matches("rasp", agents) == ("pi5claw",)
    assert tui_names.matches("", agents) == names


@pytest.mark.parametrize(
    ("text", "cursor", "part"),
    [
        ("@", 1, ""),
        ("@he", 3, "he"),
        ("@he you", 3, "he"),
        ("@he ", 4, None),
        ("he@", 3, None),
        ("", 0, None),
        ("@he", 0, None),
    ],
)
def test_the_part_of_the_name_typed_so_far(text, cursor, part):
    assert tui_names.name_part(text, cursor) == part


@pytest.mark.parametrize(
    ("text", "cursor", "whole"),
    [
        ("@he", 3, "@hermes "),
        ("@he", 2, "@hermes "),
        ("@is it up", 1, "@hermes is it up"),
        ("@he is it up", 3, "@hermes is it up"),
    ],
)
def test_the_name_replaces_what_was_typed_of_it(text, cursor, whole):
    assert tui_names.complete(text, cursor, "hermes") == whole
