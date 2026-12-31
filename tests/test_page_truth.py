"""The page never says more than hail knows, never loses an agent, and never shows its key to other users."""

import json
import sys
import threading
import time

import pytest
from page_helpers import Client, agent, serve

from hail import agents_file as af
from hail import board, cli, copies, proof, tasks
from hail.app import make_app
from hail.config import load_config
from hail.hub import Hub, Request
from hail.page import agents, jobs, launch, server
from hail.store import Store, Task, default_store


@pytest.fixture
def page(agents_file):
    agents_file(agent("echo"))
    with serve() as running:
        yield Client(running)


@pytest.fixture
def working(page, monkeypatch):
    """A background job whose agent has answered while hail is still looking at its work."""
    monkeypatch.setattr(tasks, "spawn", lambda task: None)
    sent = page.post("send", agent="echo", message="write it", expect="~/a.md", ref="r-1")[1]
    store = default_store()
    task = store.claim_task(sent["task"])
    assert task
    with store_lock(store, sent["task"]):
        store.add(sent["thread"], 1, "user", "echo", "ask", "action", "write it" + proof.instruction("~/a.md"))
        store.add(sent["thread"], 1, "echo", "user", "reply", "action", "All done!")
        yield page, store, sent


def store_lock(store, task):
    from hail import liveness

    return liveness.hold(store.lock_path(task, "run"))


def state(page, thread):
    row = next(j for j in page.get("state")[1]["jobs"] if j["thread"] == thread)
    opened = page.get("job", thread=thread)[1]
    assert (row["state"], row["note"]) == (opened["state"], opened["note"])
    return row["state"], row["note"]


def test_an_answer_is_not_a_result_while_hail_is_checking_it(working):
    page, _, sent = working
    assert state(page, sent["thread"])[0] == "running"
    assert page.post("again", thread=sent["thread"], ref="r-2")[0] == 409


def test_a_worker_that_dies_while_checking_leaves_the_job_uncertain(working):
    page, store, sent = working
    store.update_task(sent["task"], "uncertain", error="its worker stopped")
    assert state(page, sent["thread"]) == ("uncertain", "its worker stopped")
    store.add(sent["thread"], 1, "user", "echo", "ask", "action", "and now?")
    store.add(sent["thread"], 1, "echo", "user", "reply", "action", "fine")
    assert state(page, sent["thread"])[0] == "done"  # asked again since: the old task no longer counts


def test_a_job_goes_on_when_its_agent_is_removed(working, agents_file):
    page, _, sent = working
    agents_file("[policy]\nmax_hops = 2\n")
    assert state(page, sent["thread"])[0] == "running"


@pytest.mark.parametrize("stopped", [False, True])
def test_a_waiting_ask_is_written_as_answered_only_once_checked(page, monkeypatch, stopped):
    kinds = []

    def look(*_):
        kinds.append([m.kind for m in default_store().thread("t-w")])
        if stopped:
            raise KeyboardInterrupt
        return proof.Verdict("a.md is missing"), copies.Copy()

    monkeypatch.setattr(Hub, "_verify", look)
    ask = Request("write it", "echo", thread="t-w")
    if stopped:
        with pytest.raises(KeyboardInterrupt):
            make_app().hub.consult(ask)
    else:
        assert not make_app().hub.consult(ask).ok
    assert kinds == [["ask"]]
    assert [m.kind for m in default_store().thread("t-w")] == ["ask", "reply", "uncertain" if stopped else "error"]


def test_a_job_nobody_answers_goes_stale_by_itself(page):
    store, now = default_store(), time.time()
    store.add("t-k", 1, "user", "echo", "ask", "action", "hello")
    assert jobs.stamp(store, now) != jobs.stamp(store, now + 60)
    store.add("t-k", 1, "echo", "user", "reply", "action", "hi")
    assert jobs.stamp(store, now) == jobs.stamp(store, now + 60)


def test_a_message_whose_secret_was_hidden_is_not_sent_again(page):
    store = default_store()
    store.add("t-s", 1, "user", "echo", "ask", "action", "set password=hunter2hunter2 on the box")
    store.add("t-s", 1, "echo", "user", "error", "action", "no")
    assert "[redacted]" in store.thread("t-s")[0].text
    assert page.get("job", thread="t-s")[1]["can_repeat"] is False
    assert page.post("again", thread="t-s")[0] == 409


# the agents file ------------------------------------------------------------------------------------


def test_agents_added_at_the_same_moment_are_all_kept(page):
    names = [f"n{i}" for i in range(8)]
    told = {}
    threads = [
        threading.Thread(target=lambda n=n: told.update({n: page.post("add", name=n, preset="claude")[0]}))
        for n in names
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert set(told.values()) == {200} and set(names) <= set(load_config().agents)


def test_a_change_waits_for_the_other_one_then_says_so(agents_file, monkeypatch):
    from hail import liveness
    from hail.errors import HailError

    path = agents_file(agent("echo"))
    monkeypatch.setattr(af, "PATIENCE", 0.1)
    with liveness.turn(default_store().path.parent / "agents.lock", 1) as mine:
        assert mine
        with pytest.raises(HailError, match="another hail"):
            af.remove("echo")
    assert af.remove("echo") == path


@pytest.mark.parametrize("last", [False, True])
def test_notes_and_agents_put_aside_survive_a_removal(agents_file, last):
    aside = '\n# [agents.old]\n# preset = "claude"\n\n# ask before using it\n'
    after = "" if last else "[policy]\nmax_hops = 2\n"
    path = agents_file(agent("echo") + '[agents.one]\npreset = "claude"\n# its own note\n' + aside + after)
    af.remove("one")
    left = path.read_text(encoding="utf-8")
    assert left.endswith(aside + after) and "its own note" not in left


def test_windows_line_endings_stay(agents_file):
    path = agents_file("")
    path.write_bytes(b'# mine\r\n[agents.one]\r\npreset = "claude"\r\n')
    af.add("two", {"preset": "claude"}, cli.TEMPLATE)
    af.remove("one")
    assert path.read_bytes() == b'# mine\r\n[agents.two]\r\npreset = "claude"\r\n'


def test_a_file_being_read_is_replaced_a_moment_later(agents_file, monkeypatch):
    path = agents_file(agent("echo"))
    real, tries = af.os.replace, []

    def busy(a, b):
        tries.append(a)
        if len(tries) < 3:
            raise PermissionError("in use")
        real(a, b)

    monkeypatch.setattr(af.os, "replace", busy)
    af.add("two", {"preset": "claude"}, cli.TEMPLATE)
    assert len(tries) == 3 and "[agents.two]" in path.read_text(encoding="utf-8")


def test_an_agent_that_cannot_take_a_message_is_not_offered(page, monkeypatch):
    monkeypatch.setattr(agents.shutil, "which", lambda name: f"C:/npm/{name}.CMD")
    found = {a["preset"] for a in page.get("nearby")[1]["here"]}
    assert "claude" in found and not found & {"openclaw", "hermes", "agy"}


# the key --------------------------------------------------------------------------------------------


def test_the_ticket_gives_the_key_once_and_only_to_the_page(page):
    ticket = page.site.ticket.encode()
    enter = lambda body, **h: page.raw("POST", "/api/enter", body, X_Hail_Key=None, **h)[:2]  # noqa: E731
    assert enter(b"wrong")[0] == 403
    assert enter(ticket, Origin="http://evil.example")[0] == 403
    assert enter(ticket, Host="evil.example")[0] == 403
    status, told = enter(ticket)
    assert status == 200 and json.loads(told) == {"key": page.site.key}
    assert enter(ticket)[0] == enter(b"")[0] == 403


def test_the_key_is_never_on_the_command_line_of_the_browser(agents_file, monkeypatch, capsys):
    agents_file(agent("echo"))
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setattr(server.Running, "wait", lambda self: opened.append(self.site.key))
    monkeypatch.delenv("HAIL_NO_BROWSER", raising=False)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert launch.cmd_open([], cli.TEMPLATE) == 0
    link, key = opened
    assert "#ticket=" in link and key not in link
    assert f"#key={key}" in capsys.readouterr().out


def test_a_windows_error_keeps_its_accents():
    from hail.runner import decode

    assert decode("exécutable".encode(), True) == decode("exécutable".encode(), False) == "exécutable"
    if sys.platform == "win32":
        assert "\ufffd" not in decode("exécutable".encode("oem"), True)


def test_old_jobs_left_out_are_said_and_failures_among_them_are_kept(page, monkeypatch):
    monkeypatch.setattr(jobs, "LISTED", 3)
    store = default_store()
    for i in range(6):
        store.add(f"t-{i}", 1, "user", "echo", "ask", "action", "go")
        store.add(f"t-{i}", 1, "echo", "user", "error" if i == 0 else "reply", "action", "x")
    told = page.get("state")[1]
    assert told["cut"] is True and {j["thread"] for j in told["jobs"]} == {"t-5", "t-4", "t-3", "t-0"}


def test_a_job_written_while_the_list_is_read_never_leaves_it(tmp_path):
    store = Store(tmp_path / "race.db")
    task = Task(
        "k-1", "working", {"thread": "t-race", "agent": "echo", "message": "hello"}, "", "", time.time(), time.time()
    )
    read = store.threads

    def threads(*args, **kwargs):
        found = read(*args, **kwargs)
        store.add("t-race", 1, "user", "echo", "ask", "action", "hello")  # its worker writes at this very moment
        return found

    store.threads = threads
    rows = board.thread_rows(store, 50, tasks={"t-race": task})
    assert [(r.thread, r.state, r.title) for r in rows] == [("t-race", "running", "hello")]
