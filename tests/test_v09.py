"""0.9: a delegated task always comes back: dead workers show at once, promised files are checked, Claude is told."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hail import cli, liveness, notice, proof, tasks
from hail.app import make_app
from hail.config import parse_agent
from hail.errors import UsageError
from hail.hub import Outcome, Request
from hail.store import default_store

CLAUDE = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s-1", "CLAUDE_CODE_SESSION_ATTENDED": "1"}
HOLDER = """
import sys, time
from pathlib import Path
from hail import liveness
with liveness.hold(Path(sys.argv[1])):
    print("held", flush=True)
    time.sleep(60)
"""


@pytest.fixture
def journal(agents_file):
    agents_file('[agents.hermes]\npreset = "claude"\nhost = "vps"\n')
    return default_store()


def _task(store, task_id="k-00000001", status="working", **request):
    fields = {"message": "m", "agent": "hermes", "thread": "t-1", "sender": "user", **request}
    store.create_task(task_id, fields)
    if status != "submitted":
        store.claim_task(task_id)
    if status not in ("submitted", "working"):
        store.update_task(task_id, status, result="the agent's own words")
    return task_id


def _holder(path):
    proc = subprocess.Popen([sys.executable, "-c", HOLDER, str(path)], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


def _kill(proc):
    """Kill the holder and wait until it is really gone: on Windows a venv's python.exe starts the real one."""
    proc.kill()
    proc.stdout.read()  # ends when the last process holding the pipe is dead
    proc.stdout.close()
    proc.wait(10)


def _freed(path):
    """Windows frees the lock of a killed process a little later when the machine is busy."""
    deadline = time.monotonic() + 5
    while liveness.held(path) and time.monotonic() < deadline:
        time.sleep(0.05)
    return liveness.held(path) is False


def _age_created(store, seconds):
    with store._db() as db:
        db.execute("UPDATE tasks SET created = created - ?", (seconds,))


# liveness ------------------------------------------------------------------------------------------


def test_a_lock_tells_a_live_process_from_a_killed_one(tmp_path):
    path = tmp_path / "live" / "k-1.run"
    assert liveness.held(path) is None
    proc = _holder(path)
    try:
        assert liveness.held(path) is True
        with pytest.raises(liveness.AlreadyHeld), liveness.hold(path):
            pass
    finally:
        _kill(proc)
    assert path.exists() and _freed(path)
    liveness.forget(path)
    assert liveness.held(path) is None


def test_a_finished_holder_leaves_no_file(tmp_path):
    path = tmp_path / "k-1.run"
    with liveness.hold(path):
        assert path.exists()
    assert not path.exists()


def test_without_file_locks_the_work_still_runs_and_nothing_looks_dead(tmp_path, monkeypatch):
    def unsupported(_fd):
        raise OSError(95, "not supported")

    monkeypatch.setattr(liveness, "_lock", unsupported)
    path = tmp_path / "k-1.run"
    with liveness.hold(path):
        assert liveness.held(path) is None


def test_a_killed_worker_is_seen_at_once_and_its_task_is_uncertain(journal):
    task_id = _task(journal)
    proc = _holder(journal.lock_path(task_id, "run"))
    try:
        assert tasks.status(journal, task_id).status == "working"
    finally:
        _kill(proc)
    assert _freed(journal.lock_path(task_id, "run"))
    task = tasks.status(journal, task_id)
    assert task.status == "uncertain" and "worker died" in task.error
    assert not journal.lock_path(task_id, "run").exists()


def test_a_task_of_hail_08_has_no_lock_and_keeps_the_old_rule(journal):
    task_id = _task(journal)
    assert tasks.status(journal, task_id).status == "working"


def test_a_worker_that_never_starts_fails_the_task_and_cannot_run_it_later(journal):
    task_id = _task(journal, status="submitted")
    assert tasks.status(journal, task_id).status == "submitted"
    _age_created(journal, tasks.START_GRACE + 1)
    assert tasks.status(journal, task_id).status == "failed"
    assert journal.claim_task(task_id) is False


def test_a_live_worker_is_never_stale_however_long_the_computer_slept(journal):
    task_id = _task(journal)
    with journal._db() as db:
        db.execute("UPDATE tasks SET updated = 0")
    with liveness.hold(journal.lock_path(task_id, "run")):
        assert tasks.status(journal, task_id).status == "working"
    assert tasks.status(journal, task_id).status == "uncertain"


def test_prune_removes_what_killed_processes_left(journal):
    left, waiting = journal.lock_path("k-00000009", "watch"), journal.lock_path("k-00000008", "watch")
    left.parent.mkdir(parents=True, exist_ok=True)
    left.touch()
    with liveness.hold(waiting):
        journal.prune(1)
        assert not left.exists() and waiting.exists()


def test_the_worker_holds_its_lock_while_the_agent_works(journal):
    task_id = _task(journal, status="submitted")
    seen = []

    class Hub:
        def consult(self, req):
            seen.append((journal.get_task(task_id).status, liveness.held(journal.lock_path(task_id, "run"))))
            tasks.run(self, journal, task_id)  # a second worker for the same task does nothing
            return Outcome("t-1", 1, "hermes", "done", True)

    tasks.run(Hub(), journal, task_id)
    assert seen == [("working", True)]
    assert journal.get_task(task_id).status == "completed"
    assert not journal.lock_path(task_id, "run").exists()


# --expect ------------------------------------------------------------------------------------------


REMOTE = parse_agent("hermes", {"preset": "claude", "host": "vps"})
LOCAL = parse_agent("here", {"preset": "claude"})


@pytest.mark.parametrize(
    ("path", "word"),
    [
        ("C:/Program Files/Git/home/me/x.md", "Git Bash"),
        ("report.md", "full path"),
        ("  ", "path of one file"),
        ("/a\nb", "path of one file"),
    ],
)
def test_a_path_hail_could_not_check_is_refused_before_sending(path, word):
    with pytest.raises(UsageError, match=word):
        proof.validate(REMOTE, path, "action")


def test_expect_needs_action_mode_and_a_server_hail_can_ask():
    with pytest.raises(UsageError, match="advice"):
        proof.validate(REMOTE, "~/x.md", "advice")
    pinned = parse_agent("pi", {"preset": "command", "command": "x", "host": "pi", "forced_command": True})
    with pytest.raises(UsageError, match="forced_command"):
        proof.validate(pinned, "~/x.md", "action")
    proof.validate(REMOTE, "~/x.md", "action")
    proof.validate(LOCAL, "x.md", "action")


def test_a_local_file_must_exist_have_content_and_be_new(tmp_path):
    file = tmp_path / "r.md"
    now = time.time()
    assert "missing" in proof.check(LOCAL, str(file), now).problem
    file.write_text("", encoding="utf-8")
    assert "empty" in proof.check(LOCAL, str(file), now).problem
    file.write_text("data", encoding="utf-8")
    assert proof.check(LOCAL, str(file), now) == proof.Verdict()
    assert "older file" in proof.check(LOCAL, str(file), now + 3600).problem
    assert "not a file" in proof.check(LOCAL, str(tmp_path), now).problem


@pytest.mark.parametrize(
    ("out", "code", "problem", "unsure"),
    [
        (b"Welcome!\nage 3\n", 0, "", False),
        (b"age 90000\n", 0, "older file", False),
        (b"missing\n", 0, "is missing", False),
        (b"", 255, "could not check", True),
    ],
)
def test_a_remote_file_is_checked_over_ssh(monkeypatch, out, code, problem, unsure):
    calls = []

    def ssh(host, script):
        calls.append((host, script))
        return subprocess.CompletedProcess([], code, out, b"ssh: lost"), ""

    monkeypatch.setattr(proof, "ssh_run", ssh)
    monkeypatch.setattr(proof, "RETRY_PAUSE", 0)
    verdict = proof.check(REMOTE, "~/out/r.md", time.time())
    assert problem in verdict.problem and bool(problem) == bool(verdict.problem) and verdict.unsure is unsure
    assert calls[0][0] == "vps" and '"$HOME/out/r.md"' in calls[0][1]
    assert len(calls) == (2 if code == 255 else 1)


@pytest.mark.skipif(os.name == "nt", reason="needs a POSIX shell")
def test_the_remote_script_really_runs(tmp_path, monkeypatch):
    def ssh(_host, script):
        return subprocess.run(["sh", "-c", script], capture_output=True, check=False), ""

    monkeypatch.setattr(proof, "ssh_run", ssh)
    file = tmp_path / "it's $HOME.md"
    now = time.time()
    assert "missing" in proof.check(REMOTE, str(file), now).problem
    file.write_text("x", encoding="utf-8")
    assert proof.check(REMOTE, str(file), now) == proof.Verdict()
    assert "older file" in proof.check(REMOTE, str(file), now + 3600).problem


def _answers(monkeypatch, text="I wrote it."):
    sent = []

    def run(argv, **kwargs):
        sent.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, text.encode(), b"")

    monkeypatch.setattr(subprocess, "run", run)
    return sent


def test_an_answer_without_the_file_is_a_failure(journal, monkeypatch, capsys):
    sent = _answers(monkeypatch)
    monkeypatch.setattr(proof, "check", lambda *_a: proof.Verdict("the agent answered, but ~/r.md is missing"))
    assert cli.main(["hermes", "--expect", "~/r.md", "write the report"]) == 4
    out = capsys.readouterr()
    assert "I wrote it." in out.out and "~/r.md is missing" in out.err
    assert b"Write the result to this file: ~/r.md" in sent[0]["input"]
    assert [m.kind for m in journal.recent(5)] == ["ask", "reply", "error"]


def test_a_file_hail_could_not_look_for_is_uncertain_not_failed(journal, monkeypatch):
    _answers(monkeypatch)
    monkeypatch.setattr(proof, "check", lambda *_a: proof.Verdict("could not check", unsure=True))
    assert cli.main(["hermes", "--expect", "~/r.md", "write"]) == 75
    task_id = _task(journal, status="submitted", expect="~/r.md")
    tasks.run(make_app().hub, journal, task_id)
    task = journal.get_task(task_id)
    assert (task.status, task.result, task.error) == ("uncertain", "I wrote it.", "could not check")


def test_expect_is_part_of_what_a_ref_names_and_older_refs_keep_their_digest():
    plain = Request(message="m", agent="hermes")
    assert tasks._digest(plain, "user") != tasks._digest(Request(message="m", agent="hermes", expect="~/r"), "user")
    in_082 = "4a900e640f0566dcba173245e414cf83b7d017cf6632d735db5317a6b22ed5b0"
    assert tasks._digest(plain, "user") == in_082


def test_a_message_is_sent_once_not_again_as_its_own_history(journal, monkeypatch):
    sent = _answers(monkeypatch)
    cli.main(["hermes", "--thread", "t-once", "first question"])
    cli.main(["hermes", "--thread", "t-once", "second question"])
    first, second = (s["input"].decode() for s in sent)
    assert first.count("first question") == 1 and "Earlier in this thread" not in first
    assert second.count("first question") == 1 and second.count("second question") == 1


# the notice ----------------------------------------------------------------------------------------


def _hook(store, session="s-1", folder="/work", event="Stop", **env):
    raw = json.dumps({"session_id": session, "cwd": folder, "hook_event_name": event})
    return notice.hook(store, raw, {**CLAUDE, **env}, poll=0.01)


def test_claude_is_woken_with_the_id_and_never_with_the_agents_words(journal, capsys):
    task_id = _task(journal, status="completed")
    notice.register(journal, task_id, CLAUDE)
    assert _hook(journal) == notice.WAKE
    err = capsys.readouterr().err
    assert f"hail status {task_id}" in err and "completed" in err and "own words" not in err


def test_the_hook_waits_for_the_end_and_sees_a_dead_worker(journal, monkeypatch, capsys):
    task_id = _task(journal)
    notice.register(journal, task_id, CLAUDE)
    lock = journal.lock_path(task_id, "run")
    lock.parent.mkdir(parents=True, exist_ok=True)
    looks = []

    def sleep(_seconds):
        looks.append(1)
        lock.touch()  # what a killed worker leaves: a file nobody holds

    monkeypatch.setattr(notice.time, "sleep", sleep)
    assert _hook(journal) == notice.WAKE
    assert len(looks) == 1 and "without a sure result" in capsys.readouterr().err


def test_an_unread_task_is_told_to_the_next_session_in_the_folder_then_dropped(journal):
    task_id = _task(journal, status="failed")
    notice.register(journal, task_id, CLAUDE)
    assert _hook(journal) == notice.WAKE  # this session closed before reading it
    assert _hook(journal) == 0  # told once, not at every stop
    assert _hook(journal, session="s-2", event="SessionStart", folder="/elsewhere") == 0
    assert _hook(journal, session="s-2") == 0  # only a session that starts takes over
    assert _hook(journal, session="s-2", event="SessionStart") == notice.WAKE
    assert _hook(journal, session="s-3", event="SessionStart") == notice.WAKE
    assert _hook(journal, session="s-4", event="SessionStart") == 0


def test_an_old_unread_task_does_not_hide_the_one_that_still_runs(journal, capsys):
    old = _task(journal, status="completed")
    notice.register(journal, old, CLAUDE)
    assert _hook(journal) == notice.WAKE
    new = _task(journal, task_id="k-00000002", status="completed")
    notice.register(journal, new, CLAUDE)
    capsys.readouterr()
    assert _hook(journal) == notice.WAKE
    err = capsys.readouterr().err
    assert new in err and old not in err


def test_after_one_of_two_tasks_the_next_stop_waits_for_the_other(journal, monkeypatch, capsys):
    first, second = _task(journal, status="completed"), _task(journal, task_id="k-00000002")
    for task_id in (first, second):
        notice.register(journal, task_id, {**CLAUDE, "CLAUDE_CODE_SESSION_ID": "s-closed"})
    journal.place_watches("s-closed", notice._folder({"cwd": "/work"}, {}))
    assert _hook(journal, event="SessionStart") == notice.WAKE
    monkeypatch.setattr(notice.time, "sleep", lambda _s: journal.update_task(second, "completed"))
    capsys.readouterr()
    assert _hook(journal) == notice.WAKE
    assert second in capsys.readouterr().err


def test_a_session_that_starts_leaves_alone_what_a_live_one_waits_for(journal):
    task_id = _task(journal, status="completed")
    notice.register(journal, task_id, CLAUDE)
    journal.place_watches("s-1", notice._folder({"cwd": "/work"}, {}))
    with liveness.hold(journal.lock_path(task_id, "watch")):
        assert _hook(journal, session="s-2", event="SessionStart") == 0
    assert journal.untold("s-1") == (task_id,)


def test_status_run_by_claude_ends_the_notices_but_yours_does_not(journal, monkeypatch, capsys):
    task_id = _task(journal, status="completed")
    notice.register(journal, task_id, CLAUDE)
    for name in CLAUDE:
        monkeypatch.delenv(name, raising=False)
    cli.main(["status", task_id])
    assert _hook(journal) == notice.WAKE
    for name, value in CLAUDE.items():
        monkeypatch.setenv(name, value)
    cli.main(["status", task_id])
    assert _hook(journal) == 0


def test_reading_a_task_that_still_runs_does_not_end_the_notices(journal):
    task_id = _task(journal)
    notice.register(journal, task_id, CLAUDE)
    notice.opened(journal, journal.get_task(task_id), CLAUDE)
    assert journal.unseen_ids() == (task_id,)


def test_the_hook_stops_waiting_when_its_session_is_gone(journal):
    task_id = _task(journal)
    notice.register(journal, task_id, CLAUDE)
    gone = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    ended = liveness.watch_process(gone.pid)
    assert ended() is False
    gone.communicate(b"\n", timeout=20)
    assert ended() is True
    assert _hook(journal, CLAUDE_PID=str(gone.pid)) == 0
    assert journal.untold("s-1") == (task_id,)


def test_a_task_sent_by_a_one_shot_run_is_told_to_the_next_session(journal):
    notice.register(journal, _task(journal, status="completed"), CLAUDE)
    assert _hook(journal, CLAUDE_CODE_SESSION_ATTENDED="0") == 0
    assert _hook(journal, session="s-2", event="SessionStart") == notice.WAKE


def test_two_sessions_never_wait_for_the_same_task(journal):
    task_id = _task(journal, status="completed")
    notice.register(journal, task_id, CLAUDE)
    with liveness.hold(journal.lock_path(task_id, "watch")):
        assert _hook(journal) == 0
    assert _hook(journal) == notice.WAKE


def test_one_shot_runs_bad_input_and_plain_terminals_are_left_alone(journal):
    task_id = _task(journal, status="completed")
    notice.register(journal, task_id, {})
    assert journal.unseen_ids() == ()
    notice.register(journal, task_id, CLAUDE)
    assert _hook(journal, CLAUDE_CODE_SESSION_ATTENDED="0") == 0
    for raw in ("", "[]", "{}", "not json"):
        assert notice.hook(journal, raw, CLAUDE) == 0


def test_only_a_notice_can_exit_2(journal, monkeypatch, capsys):
    def broken(*_a):
        raise UsageError("boom")

    monkeypatch.setattr(notice, "hook", broken)
    monkeypatch.setattr(sys, "stdin", open(os.devnull, encoding="utf-8"))  # noqa: SIM115
    assert cli.main(["_hook"]) == 1
    assert "boom" in capsys.readouterr().err


def test_send_registers_the_session_and_prune_forgets_it(journal, monkeypatch, capsys):
    monkeypatch.setattr(tasks, "spawn", lambda _id: None)
    for name, value in CLAUDE.items():
        monkeypatch.setenv(name, value)
    assert cli.main(["send", "hermes", "--json", "long work"]) == 0
    task_id = json.loads(capsys.readouterr().out)["id"]
    assert journal.unseen_ids() == (task_id,)
    assert "expect" not in journal.get_task(task_id).request
    journal.update_task(task_id, "completed")
    with journal._db() as db:
        db.execute("UPDATE tasks SET updated = 0")
    journal.prune(1)
    assert journal.unseen_ids() == ()


def test_the_plugin_hooks_only_run_hail_and_outlast_what_they_wait_for():
    hooks = json.loads((Path(__file__).parent.parent / "plugin/hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    handlers = [h for groups in hooks.values() for g in groups for h in g["hooks"]]
    assert {(h["command"], *h["args"]) for h in handlers} == {("hail", "_hook"), ("hail", "_watch")}
    assert all(h["asyncRewake"] for h in handlers)
    assert all(h["timeout"] > notice.GIVE_UP for h in handlers if h["args"] == ["_hook"])
    watchers = [
        (event, h) for event, groups in hooks.items() for g in groups for h in g["hooks"] if h["args"] == ["_watch"]
    ]
    assert [event for event, _ in watchers] == ["SessionStart"] and watchers[0][1]["timeout"] >= 1800
    assert all("hail *" in h["if"] for g in hooks["PostToolUse"] for h in g["hooks"])
