"""0.8.2: long background tasks (task_timeout) and the 'uncertain' state (no answer is not an error)."""

import subprocess
import time

import pytest

from hail import board, cli, runner, tasks
from hail.app import make_app
from hail.config import MAX_TASK_TIMEOUT, ConfigError, load_config, parse_agent
from hail.errors import Temporary, Uncertain
from hail.hub import Request
from hail.store import default_store

CONFIG = """
[agents.hermes]
preset = "claude"
host = "vps"
timeout = 60
task_timeout = 900
"""


@pytest.fixture
def one(agents_file):
    agents_file(CONFIG)


@pytest.fixture
def too_slow(monkeypatch):
    """Every agent call runs out of time; returns the limits that were applied."""
    limits = []

    def run(argv, **kwargs):
        limits.append((kwargs["timeout"], argv[-1]))
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    return limits


def _task(store, ref=None, req=None):
    req = req or Request(message="long search", agent="hermes")
    digest = tasks._digest(req, "user")
    fields = {"message": req.message, "agent": req.agent, "thread": "t-long", "sender": "user"}
    return store.create_task("k-00000001", fields, ref=ref, digest=digest)


# the setting ---------------------------------------------------------------------------------------


def test_background_tasks_get_thirty_minutes_by_default_and_never_less_than_an_ask():
    assert parse_agent("a", {"preset": "claude"}).task_timeout == 1800
    assert parse_agent("a", {"preset": "claude", "timeout": 3600}).task_timeout == 3600


def test_task_timeout_is_a_setting_not_a_template_variable():
    agent = parse_agent("a", {"preset": "claude", "timeout": 60, "task_timeout": 900})
    assert (agent.timeout, agent.task_timeout) == (60, 900)
    assert "task_timeout" not in agent.variables


@pytest.mark.parametrize("value", [0, True, "900", 59, MAX_TASK_TIMEOUT + 1])
def test_bad_task_timeouts_are_refused(value):
    with pytest.raises(ConfigError, match="task_timeout"):
        parse_agent("a", {"preset": "claude", "timeout": 60, "task_timeout": value})


def test_a_task_always_ends_before_it_is_declared_stale():
    assert MAX_TASK_TIMEOUT < tasks.STALE_AFTER


def test_hail_add_writes_task_timeout_as_a_number(agents_file):
    agents_file("")
    assert cli.main(["add", "h", "--preset", "claude", "--set", "task_timeout=900"]) == 0
    assert load_config().agents["h"].task_timeout == 900


# which limit applies -------------------------------------------------------------------------------


def test_an_ask_keeps_the_short_limit(one, too_slow):
    with pytest.raises(Uncertain):
        make_app().hub.consult(Request(message="hi", agent="hermes"))
    assert too_slow[0][0] == 60 and "timeout -k 5 60" in too_slow[0][1]


def test_a_background_task_gets_the_long_limit_here_and_on_the_server(one, too_slow):
    store = default_store()
    tasks.run(make_app().hub, store, _task(store))
    assert too_slow[0][0] == 900 and "timeout -k 5 900" in too_slow[0][1]


def test_ssh_keeps_a_quiet_connection_alive():
    assert "ServerAliveInterval=30" in runner.SSH_OPTIONS


# uncertain is not an error --------------------------------------------------------------------------


def test_no_answer_in_time_is_journaled_as_uncertain(one, too_slow):
    with pytest.raises(Uncertain, match="part of the work") as caught:
        make_app().hub.consult(Request(message="hi", agent="hermes"))
    assert isinstance(caught.value, Temporary) and caught.value.exit_code == 75
    assert "hail send" in str(caught.value)
    assert [m.kind for m in default_store().recent(5)] == ["ask", "uncertain"]


def test_a_task_that_ran_out_of_time_is_uncertain_and_its_ref_does_not_run_it_again(one, too_slow, monkeypatch, capsys):
    store = default_store()
    task_id = _task(store, ref="job-1")
    tasks.run(make_app().hub, store, task_id)
    task = store.get_task(task_id)
    assert task.status == "uncertain" and "hail send" not in task.error
    monkeypatch.setattr(tasks, "spawn", lambda _id: pytest.fail("the work would run twice"))
    again = tasks.submit(store, Request(message="long search", agent="hermes"), "t-new", "user", ref="job-1")
    assert again.reused and again.id == task_id
    assert cli.main(["status", task_id]) == 75
    assert "uncertain" in capsys.readouterr().out


def _ssh_exit_255(monkeypatch, seconds):
    clock = iter([0.0, seconds])
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(clock))
    done = subprocess.CompletedProcess([], 255, b"", b"client_loop: send disconnect: Connection reset")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: done)


def test_a_connection_lost_on_the_way_is_uncertain(monkeypatch):
    _ssh_exit_255(monkeypatch, 300.0)
    with pytest.raises(Uncertain, match="connection"):
        runner.ask(parse_agent("h", {"preset": "claude", "host": "vps"}), "hi")


def test_an_ssh_that_never_connected_is_still_a_plain_temporary_error(monkeypatch):
    _ssh_exit_255(monkeypatch, 1.0)
    with pytest.raises(Temporary) as caught:
        runner.ask(parse_agent("h", {"preset": "claude", "host": "vps"}), "hi")
    assert not isinstance(caught.value, Uncertain)


# hail tui ------------------------------------------------------------------------------------------


def test_a_long_task_stays_in_progress_until_its_own_limit(one):
    store, config = default_store(), load_config()
    store.add("t-long", 1, "user", "hermes", "ask", "action", "long search")
    store.add("t-short", 1, "user", "hermes", "ask", "action", "quick one")
    task_id = _task(store)
    assert store.claim_task(task_id)
    later = time.time() + 60 + board.PENDING_MARGIN + 1
    assert board.pending(store, config, later).threads == {"t-long"}
    assert not board.pending(store, config, time.time() + 900 + board.PENDING_MARGIN + 1).threads


def test_an_uncertain_answer_ends_the_wait_and_is_shown_as_agent_side(one, too_slow):
    with pytest.raises(Uncertain):
        make_app().hub.consult(Request(message="hi", agent="hermes", thread="t-x"))
    store = default_store()
    assert not board.pending(store, load_config(), time.time()).threads
    assert board.message_lines(store, "t-x")[-1].kind == "uncertain"


# no second run of work that may have been done --------------------------------------------------------


def _remote():
    return parse_agent("h", {"preset": "claude", "host": "vps"})


def _ssh_255(monkeypatch, seconds, out=b"", err=b""):
    clock = iter([0.0, seconds] * 2)
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(runner.time, "sleep", lambda _s: None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 255, out, err))


def test_a_connection_lost_after_some_output_is_uncertain_and_keeps_that_output(monkeypatch):
    _ssh_255(monkeypatch, 300.0, b"first half of the report", b"client_loop: send disconnect: Broken pipe")
    with pytest.raises(Uncertain, match="first half of the report"):
        runner.ask(_remote(), "hi")


def test_a_slow_failure_before_login_is_not_uncertain(monkeypatch):
    _ssh_255(monkeypatch, 40.0, err=b"ssh: connect to host vps port 22: Connection timed out")
    with pytest.raises(Temporary) as caught:
        runner.ask(_remote(), "hi")
    assert not isinstance(caught.value, Uncertain)


def test_a_dead_worker_leaves_its_task_uncertain_unless_it_never_started(one):
    store = default_store()
    started = _task(store)
    assert store.claim_task(started)
    waiting = store.create_task("k-00000002", {"message": "x", "agent": "hermes"})
    time.sleep(0.02)
    assert store.reap_stale(0.001) == 2
    assert (store.get_task(started).status, store.get_task(waiting).status) == ("uncertain", "failed")


def test_a_huge_timeout_does_not_push_tasks_past_the_stale_limit():
    assert parse_agent("a", {"preset": "claude", "timeout": 30000}).task_timeout == MAX_TASK_TIMEOUT


def test_a_stored_task_can_still_be_read_by_0_8_1(one, monkeypatch):
    monkeypatch.setattr(tasks, "spawn", lambda _id: None)
    store = default_store()
    sub = tasks.submit(store, Request(message="x", agent="hermes"), "t-a", "user")
    assert "background" not in store.get_task(sub.id).request
