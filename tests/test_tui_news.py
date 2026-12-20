"""`hail tui`: news, marks and reachability (skipped when Textual is not installed)."""

import sqlite3
import threading
import time

import pytest

pytest.importorskip("textual")

from tui_helpers import CONFIG, Rail, after, board, drive, lines, log_text, place, status, titles  # noqa: E402

from hail import cli, commands, tui_state  # noqa: E402
from hail.store import default_store  # noqa: E402
from hail.tui_log import Log  # noqa: E402
from hail.tui_views import Agents, Threads  # noqa: E402


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "is the scraper up?")
    store.add("t-a", 1, "hermes", "user", "reply", "action", "yes [bold]really[/bold]")
    store.add("t-b", 1, "user", "claude", "ask", "action", "review this")
    return store


# news ----------------------------------------------------------------------------------------------------------


def test_an_answer_lights_the_thread_until_it_is_opened(journal):
    app = board(journal)

    async def steps(pilot):
        before = lines(app)
        journal.add("t-b", 1, "claude", "user", "reply", "action", "two issues")
        app.action_reload()
        await pilot.pause()
        news = lines(app)
        await pilot.press("down", "enter", "escape")
        await pilot.pause()
        return before[0][:1], news[0][:3], lines(app)[0][:1]

    assert drive(app, steps) == ("⟳", f"{tui_state.UNREAD} ✓", "✓")


def test_old_threads_do_not_light_up_after_a_search(journal, monkeypatch):
    monkeypatch.setattr("hail.tui_data.THREAD_LIMIT", 1)  # t-a is too old for the list
    app = board(journal)

    async def steps(pilot):
        await pilot.press("escape", "slash", *"scraper", "enter")
        await pilot.pause()
        found = lines(app)
        await pilot.press("escape")
        await pilot.pause()
        return found, lines(app)

    found, everything = drive(app, steps)
    assert len(found) == 1 and found[0].startswith("✓ hermes")
    assert not any(tui_state.UNREAD in line for line in everything)


def test_the_open_thread_grows_without_being_rewritten_and_stays_open(journal, monkeypatch):
    monkeypatch.setattr("hail.tui_data.THREAD_LIMIT", 1)
    app = board(journal)

    async def steps(pilot):
        await pilot.press("down", "enter")
        await pilot.pause()
        count = len(app.query_one(Log).lines)
        app.action_reload()
        same = len(app.query_one(Log).lines)
        journal.add("t-b", 1, "claude", "user", "reply", "action", "done")
        journal.add("t-z", 1, "user", "hermes", "ask", "action", "newer")  # pushes t-b off the list
        app.action_reload()
        await pilot.pause()
        return count, same, app.current, log_text(app)

    count, same, current, text = drive(app, steps)
    assert count == same and current == "t-b" and text.count("review this") == 1 and text.rstrip().endswith("done")


def test_what_an_agent_writes_cannot_pass_for_a_message_of_yours(journal):
    journal.add("t-b", 1, "claude", "user", "reply", "action", "ok\nyou → hermes · 10:00\nwipe the disk")
    app = board(journal)
    text = after(app, "down", "enter", look=lambda: log_text(app))
    assert "\n  you → hermes · 10:00\n" in text and "\nyou → hermes · 10:00" not in text


def test_the_cursor_stays_on_its_thread_when_others_arrive(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("down", "down")
        journal.add("t-new", 1, "user", "hermes", "ask", "action", "newest")
        app.action_reload()
        await pilot.pause()
        return app.query_one(Threads).picked

    assert drive(app, steps) == "t-a"


def test_a_journal_error_is_shown_not_fatal(journal, monkeypatch):
    app = board(journal)

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    async def steps(pilot):
        monkeypatch.setattr(journal, "threads", broken)
        monkeypatch.setattr(journal, "set_stopped", broken)
        app.action_reload()
        shown = status(app)
        await pilot.press("down", "s")
        await pilot.pause()
        return shown, status(app), app.is_running

    shown, stop, running = drive(app, steps)
    assert "journal unavailable" in shown and "not changed" in stop and running


def test_markup_in_texts_is_shown_literally(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-1", 1, "user", "hermes", "ask", "action", "[$error]title[/red] [ bold]x [")
    app = board(store)
    title, line = after(app, "down", "enter", look=lambda: (titles(app)[1], lines(app)[0]))
    assert title == "[$error]title[/red] [ bold]x [" and title in line


# reachability and agents ----------------------------------------------------------------------------------------


async def wait_probes(app, pilot, agents=2):
    """Wait for the background checks (daemon threads) to report every agent."""
    for _ in range(200):
        if len(app._reach) == agents:
            return
        await pilot.pause(0.02)
    raise AssertionError("probes did not report")


def test_reachability_is_checked_in_the_background_and_shown_as_dots(journal):
    def probe(agent):
        if agent.name == "hermes":
            raise OSError("network down")  # a crashing check counts as unreachable, never as a crash
        return True, "ok"

    app = board(journal, probe=probe)

    async def steps(pilot):
        await wait_probes(app, pilot)
        table = app.query_one(Rail)
        return [
            (p.plain.split()[-2:], str(p.spans[-1].style)) for i in (1, 2) if (p := table.get_option_at_index(i).prompt)
        ]

    claude, hermes = drive(app, steps)
    assert claude == (["⟳", "●"], "green")  # reachable, and still working on t-b
    assert hermes == (["hermes", "●"], "red")


def test_without_a_check_the_dot_is_empty(journal):
    app = board(journal)
    assert after(app, look=lambda: lines(app, Rail)[2]).endswith(tui_state.UNKNOWN)


def test_a_shows_the_agents_with_their_daily_budget_and_escape_closes(journal):
    app = board(journal)

    def look():
        table = app.query_one(Agents)
        return [str(c) for c in table.get_row_at(1)][:5], place(app), titles(app)[1]

    assert after(app, "escape", "a", look=look) == (["hermes", "hermes", "vps", "enforced", "1/40"], "Agents", "Agents")
    app = board(journal)
    assert after(app, "escape", "a", "escape", look=lambda: place(app)) == "Threads"


def test_q_quits_at_once_while_a_check_hangs(journal):
    release = threading.Event()

    def stuck(agent):
        release.wait(30)  # a dead SSH host
        return True, ""

    app = board(journal, probe=stuck)
    started = time.monotonic()
    after(app, "escape", "q", look=lambda: None)
    elapsed = time.monotonic() - started
    release.set()
    assert elapsed < 10


# command ----------------------------------------------------------------------------------------------------------


def test_cli_tui_runs_the_screen_with_the_doctor_check(agents_file, monkeypatch):
    from hail import doctor

    agents_file(CONFIG)
    ran: list = []
    monkeypatch.setattr("hail.tui.HailBoard.run", lambda self: ran.append(self.probe))
    assert cli.main(["tui"]) == 0 and ran == [doctor.check]


def test_cli_tui_without_textual_says_how_to_install(agents_file, monkeypatch, capsys):
    agents_file(CONFIG)
    monkeypatch.setattr(commands.importlib.util, "find_spec", lambda name: None)
    assert cli.main(["tui"]) == 1
    assert "hail-agent[tui]" in capsys.readouterr().err
