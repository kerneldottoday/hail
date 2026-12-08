"""hail 0.8 "Cockpit" on the screen: n (new thread), / (search), reachability dots, waiting marks."""

import asyncio

import pytest

pytest.importorskip("textual")

from textual.widgets import DataTable, Input, Static  # noqa: E402

from hail import tui_state  # noqa: E402
from hail.config import load_config  # noqa: E402
from hail.store import default_store  # noqa: E402
from hail.tui import HailBoard  # noqa: E402

CONFIG = """
[agents.claude]
preset = "claude"

[agents.hermes]
preset = "hermes"
host = "vps"
"""


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "is the scraper up?")
    store.add("t-a", 1, "hermes", "user", "reply", "action", "yes")
    store.add("t-b", 1, "user", "claude", "ask", "action", "review this")
    return store


def drive(app, steps):
    async def go():
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            return await steps(pilot)

    return asyncio.run(go())


def board(store, sent=None, probe=None):
    def submit(agent, thread, message):
        sent.append((agent, thread, message))
        return "k-1"

    return HailBoard(store, load_config(), submit, probe=probe)


async def wait_probes(app, pilot, agents: int = 2) -> None:
    """Wait for the background probes (daemon threads) to report every agent."""
    for _ in range(200):
        if len(app._reach) == agents:
            return
        await pilot.pause(0.02)
    raise AssertionError("probes did not report")


def status_text(app) -> str:
    return str(app.query_one("#status", Static).render())


def threads(app) -> list[str]:
    table = app.query_one("#threads", DataTable)
    return [str(table.get_row_at(i)[0]) for i in range(table.row_count)]


def folder_marks(app) -> dict[str, str]:
    table = app.query_one("#folders", DataTable)
    return {str(table.get_row_at(i)[0]): str(table.get_row_at(i)[2]) for i in range(table.row_count)}


# n: new thread ------------------------------------------------------------------------------------


def test_n_in_an_agent_folder_starts_a_thread_with_that_agent_and_opens_it(journal):
    sent: list = []
    app = board(journal, sent)

    async def steps(pilot):
        await pilot.press("0", "j", "j", "n")  # folder hermes
        await pilot.pause()
        placeholder = app.query_one("#reply", Input).placeholder
        mode = str(app.query_one("#mode", Static).render())
        await pilot.press(*"is it up?", "enter")
        await pilot.pause()
        return placeholder, mode, app.current, status_text(app)

    placeholder, mode, current, status = drive(app, steps)
    assert "hermes" in placeholder and mode == "INSERT"
    ((agent, thread, message),) = sent
    assert (agent, message) == ("hermes", "is it up?") and thread.startswith("t-") and thread not in ("t-a", "t-b")
    assert current == thread and "k-1" in status


def test_n_elsewhere_takes_the_agent_from_the_first_word(journal):
    sent: list = []
    app = board(journal, sent)

    async def steps(pilot):
        await pilot.press("n", *"claude hello there", "enter")
        await pilot.pause()

    drive(app, steps)
    assert [(a, m) for a, _, m in sent] == [("claude", "hello there")]


def test_n_with_an_unknown_agent_sends_nothing_and_says_why(journal):
    sent: list = []
    app = board(journal, sent)

    async def steps(pilot):
        await pilot.press("n", *"nobody hi", "enter")
        await pilot.pause()
        return status_text(app), app.current

    status, current = drive(app, steps)
    assert sent == [] and current is None and "claude, hermes" in status


# /: search ---------------------------------------------------------------------------------------------


def test_slash_filters_threads_and_escape_clears_the_search(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("slash", *"scraper", "enter")
        await pilot.pause()
        found, status = threads(app), status_text(app)
        await pilot.press("escape")
        await pilot.pause()
        return found, status, threads(app)

    found, status, after = drive(app, steps)
    assert found == ["t-a"] and "scraper" in status
    assert after == ["t-b", "t-a"]


def test_an_empty_search_shows_everything_again(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("slash", *"nothing-matches", "enter")
        await pilot.pause()
        empty = threads(app)
        await pilot.press("slash", "enter")
        await pilot.pause()
        return empty, threads(app)

    assert drive(app, steps) == ([], ["t-b", "t-a"])


def test_escape_closes_the_thread_before_the_search(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("slash", *"scraper", "enter", "enter")  # search, then open t-a
        await pilot.pause()
        opened = app.current
        await pilot.press("escape")
        await pilot.pause()
        return opened, app.current, threads(app)

    assert drive(app, steps) == ("t-a", None, ["t-a"])  # the search stays until the next escape


# reachability and waiting -----------------------------------------------------------------------------


def test_reachability_is_probed_in_the_background_and_shown_as_dots(journal):
    probed: list = []

    def probe(agent):
        probed.append(agent.name)
        if agent.name == "hermes":
            raise OSError("network down")  # a crashing probe counts as unreachable, never as a crash
        return True, "ok"

    app = board(journal, probe=probe)

    async def steps(pilot):
        await wait_probes(app, pilot)
        return folder_marks(app), app.is_running

    marks, running = drive(app, steps)
    assert running and sorted(probed) == ["claude", "hermes"]
    assert marks["claude"] == f"{tui_state.UP} {tui_state.BUSY}"  # reachable, and t-b still waits on it
    assert marks["hermes"] == tui_state.UP and marks["All"] == ""


def test_without_a_probe_agents_show_unknown_and_the_waiting_thread_is_marked(journal):
    app = board(journal)

    async def steps(pilot):
        table = app.query_one("#threads", DataTable)
        flag = str(table.get_row_at(table.get_row_index("t-b"))[4])
        return folder_marks(app)["hermes"], flag

    assert drive(app, steps) == (tui_state.UNKNOWN, tui_state.BUSY)


def test_the_agents_view_shows_reachability_last(journal):
    app = board(journal, probe=lambda agent: (agent.name == "claude", "detail"))

    async def steps(pilot):
        await wait_probes(app, pilot)
        await pilot.press("a")
        await pilot.pause()
        table = app.query_one("#agents", DataTable)
        return {str(table.get_row_at(i)[0]): str(table.get_row_at(i)[-1]) for i in range(table.row_count)}

    assert drive(app, steps) == {"claude": f"{tui_state.UP} {tui_state.BUSY}", "hermes": tui_state.UP}


def test_cli_tui_probes_with_the_doctor_check(agents_file, monkeypatch):
    from hail import cli, doctor

    agents_file(CONFIG)
    ran: list = []
    monkeypatch.setattr("hail.tui.HailBoard.run", lambda self: ran.append(self.probe))
    assert cli.main(["tui"]) == 0 and ran == [doctor.check]


# review fixes ---------------------------------------------------------------------------------------------


def test_q_quits_at_once_while_a_probe_hangs(journal):
    import threading
    import time

    release = threading.Event()

    def stuck(agent):
        release.wait(30)  # a dead SSH host
        return True, ""

    app = board(journal, probe=stuck)

    async def steps(pilot):
        await pilot.press("q")
        await pilot.pause()

    started = time.monotonic()
    drive(app, steps)
    elapsed = time.monotonic() - started
    release.set()
    assert elapsed < 10 and not app.is_running


def test_a_search_picks_up_new_matching_messages(journal):
    app = board(journal)

    async def steps(pilot):
        await pilot.press("slash", *"scraper", "enter")
        await pilot.pause()
        journal.add("t-c", 1, "user", "claude", "ask", "action", "scraper again")
        journal.add("t-d", 1, "user", "claude", "ask", "action", "unrelated")
        await pilot.press("g")
        await pilot.pause()
        return threads(app)

    assert drive(app, steps) == ["t-c", "t-a"]


def test_a_prompt_never_reuses_text_left_by_another(journal):
    sent: list = []
    app = board(journal, sent)

    async def steps(pilot):
        await pilot.press("j", "enter", "r", *"half a reply")
        app.query_one("#threads", DataTable).focus()  # focus leaves the box without escape
        await pilot.pause()
        app.action_new_thread()
        await pilot.pause()
        value = app.query_one("#reply", Input).value
        await pilot.press(*"claude fresh", "enter")
        await pilot.pause()
        return value

    assert drive(app, steps) == "" and [(a, m) for a, _, m in sent] == [("claude", "fresh")]
