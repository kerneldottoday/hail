"""`hail tui`: writing to agents, searching, stopping."""

import pytest

pytest.importorskip("textual")

from textual.widgets import Static  # noqa: E402
from tui_helpers import CONFIG, after, board, drive, lines, log_text, place, status, titles, typed  # noqa: E402

from hail.store import default_store  # noqa: E402
from hail.tui_views import Box  # noqa: E402


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "is the scraper up?")
    store.add("t-a", 1, "hermes", "user", "reply", "action", "yes")
    store.add("t-b", 1, "user", "claude", "ask", "action", "review this")
    return store


# a new message ------------------------------------------------------------------------------------------------


def test_type_and_enter_sends_a_new_thread_and_the_box_is_ready_again(journal):
    sent: list = []
    app = board(journal, sent)
    shown = after(app, "=go", "enter", look=lambda: (status(app), typed(app), place(app), app.current))
    assert [(a, m) for a, _, m in sent] == [("claude", "go")] and sent[0][1].startswith("t-")
    assert shown == ("sent to claude", "", "Box", None)


def test_at_name_sends_to_that_agent_and_the_box_says_so_while_typing(journal):
    sent: list = []
    app = board(journal, sent)
    titled = after(app, "=@herm is it up?", look=lambda: titles(app)[0])  # an alias works too
    assert titled == "Ask hermes"
    app = board(journal, sent)
    after(app, "=@herm is it up?", "enter", look=lambda: None)
    assert [(a, m) for a, _, m in sent] == [("hermes", "is it up?")]


@pytest.mark.parametrize(
    ("text", "why"), [("@nobody hi", "no agent nobody"), ("@hermes ", "after @hermes"), ("hi", "too many tasks")]
)
def test_what_cannot_go_stays_in_the_box(journal, text, why):
    sent: list = []
    app = board(journal, sent, fail="too many tasks" if text == "hi" else None)
    shown = after(app, f"={text}", "enter", look=lambda: (status(app), typed(app)))
    assert sent == [] and why in shown[0] and shown[1] == text


def test_enter_on_an_empty_box_does_nothing(journal):
    sent: list = []
    app = board(journal, sent)
    shown = after(app, "=go", "enter", "enter", "=q", look=lambda: (place(app), typed(app), app.is_running))
    assert shown == ("Box", "q", True) and len(sent) == 1  # a double enter, then typing: nothing is taken as a key


def test_a_second_enter_queued_while_sending_does_not_send_twice(journal):
    sent: list = []
    app = board(journal, sent)

    async def steps(pilot):
        await pilot.press(*"go")
        await app.query_one(Box).action_submit()
        await app.query_one(Box).action_submit()
        await pilot.pause()

    drive(app, steps)
    assert len(sent) == 1


def test_quitting_warns_once_about_an_unsent_message(journal):
    app = board(journal)
    assert "not sent yet" in after(app, "=draft", "escape", "q", look=lambda: status(app)) and app.return_code is None
    app = board(journal)
    after(app, "=draft", "escape", "q", "q", look=lambda: None)
    assert app.return_code == 0


def test_the_agent_does_not_change_under_your_fingers(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press(*"hel")
        journal.add("t-c", 1, "user", "hermes", "ask", "action", "from another terminal")
        app.action_reload()
        await pilot.pause()
        return titles(app)[0], typed(app)

    assert drive(app, steps) == ("Ask claude", "hel")


# a reply --------------------------------------------------------------------------------------------------------


def test_a_reply_goes_to_the_thread_on_screen(journal):
    sent: list = []
    app = board(journal, sent)
    current = after(app, "down", "down", "enter", "=go on", "enter", look=lambda: app.current)
    assert sent == [("hermes", "t-a", "go on")] and current == "t-a"


def test_a_reply_goes_where_the_box_says_even_if_the_thread_moves(journal):
    sent: list = []
    app = board(journal, sent)

    async def steps(pilot):
        await pilot.press("down", "down", "enter")
        await pilot.pause()
        journal.add("t-a", 2, "hermes", "claude", "ask", "advice", "what do you think?")
        app.action_reload()
        await pilot.press(*"ok")
        title = titles(app)[0]
        await pilot.press("enter")
        await pilot.pause()
        return title

    assert drive(app, steps) == "Reply to hermes" and sent == [("hermes", "t-a", "ok")]


def test_a_draft_stays_where_it_was_typed(journal):
    sent: list = []
    app = board(journal, sent)
    in_thread = after(app, "=new one", "down", "enter", look=lambda: typed(app))
    assert in_thread == ""  # never sent to the wrong place
    app = board(journal, sent)
    assert after(app, "=new one", "down", "enter", "=re", "escape", look=lambda: typed(app)) == "new one"
    app = board(journal, sent)
    assert after(app, "=new one", "down", "enter", "=re", "escape", "enter", look=lambda: typed(app)) == "re"
    assert sent == []


def test_nobody_to_reply_to(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-note", 0, "user", "", "human", "action", "a note")
    sent: list = []
    app = board(store, sent)
    shown = after(app, "down", "enter", "r", look=lambda: (titles(app)[0], place(app), status(app)))
    assert shown == ("Nobody to reply to here", "Log", "nobody to reply to here")


# background tasks ------------------------------------------------------------------------------------------------


def test_a_lost_task_says_why_under_the_thread(journal):
    journal.create_task("k-1", {"thread": "t-b", "agent": "claude", "message": "review this"})
    journal.claim_task("k-1")
    journal.end_lost("k-1", "the background worker died")
    app = board(journal)
    note = after(app, "down", "enter", look=lambda: str(app.query_one("#note", Static).render()))
    assert note == "? the background worker died"


def test_a_message_just_sent_can_be_opened_and_answered(journal):
    journal.create_task("k-1", {"thread": "t-new", "agent": "hermes", "message": "just sent"})
    app = board(journal)

    async def steps(pilot):
        first = lines(app)[0]
        await pilot.press("down", "enter")
        await pilot.pause()
        early = titles(app)
        journal.add("t-new", 1, "user", "hermes", "ask", "action", "just sent")
        app.action_reload()
        await pilot.pause()
        return first, early, titles(app), log_text(app)

    first, early, later, text = drive(app, steps)
    assert first.startswith("⟳ hermes") and early == ("Nobody to reply to here", "just sent")
    assert later == ("Reply to hermes", "just sent") and "just sent" in text


# search -----------------------------------------------------------------------------------------------------------


def test_search_lists_the_matches_new_ones_included_and_escape_shows_everything(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("escape", "slash", *"SCRAPER", "enter")
        await pilot.pause()
        one = titles(app)[1], len(lines(app)), place(app)
        journal.add("t-c", 1, "user", "hermes", "ask", "action", "restart the scraper")
        app.action_reload()
        await pilot.pause()
        two = len(lines(app))
        await pilot.press("escape")
        await pilot.pause()
        return one, two, titles(app)[1]

    assert drive(app, steps) == (('Search "SCRAPER" (1)', 1, "Threads"), 2, "Latest (3)")


def test_a_search_that_finds_nothing_says_so_and_an_empty_one_shows_everything(journal):
    app = board(journal)
    nothing = after(app, "escape", "slash", "=zzz", "enter", look=lambda: str(app.query_one("#empty", Static).render()))
    assert nothing == "no thread matches"
    app = board(journal)
    shown = after(app, "escape", "slash", "=zzz", "enter", "escape", "slash", "enter", look=lambda: titles(app)[1])
    assert shown == "Latest (2)"


def test_cancelling_a_search_gives_the_message_back(journal):
    sent: list = []
    app = board(journal, sent)
    shown = after(app, "=draft", "escape", "slash", "=word", "escape", look=lambda: (typed(app), titles(app)))
    assert shown == ("draft", ("Ask claude", "Latest (2)")) and sent == []


def test_slash_twice_keeps_the_message_put_aside(journal):
    app = board(journal)
    assert after(app, "=draft", "escape", "slash", "tab", "slash", "escape", look=lambda: typed(app)) == "draft"


def test_a_broad_search_keeps_showing_the_newest(journal, monkeypatch):
    for name in ("hail.store.MAX_MATCHES", "hail.tui_data.MAX_MATCHES"):
        monkeypatch.setattr(name, 3)
    app = board(journal)

    async def steps(pilot):
        await pilot.press("escape", "slash", "r", "enter")
        for i in range(9):
            journal.add(f"t-{i}", 1, "user", "hermes", "ask", "action", f"r number {i}")
            app.action_reload()
        await pilot.pause()
        return [r.thread for r in app.feed.listed]

    assert drive(app, steps) == ["t-8", "t-7", "t-6"]


# stop ---------------------------------------------------------------------------------------------------------------


def test_s_stops_and_resumes_the_thread_under_the_cursor(journal):
    app = board(journal)
    assert "stopped" in after(app, "down", "down", "s", look=lambda: lines(app)[1])
    assert journal.is_stopped("t-a") and not journal.is_stopped("t-b")
    app = board(journal)
    assert after(app, "down", "down", "s", look=lambda: status(app)) == "resumed" and not journal.is_stopped("t-a")
