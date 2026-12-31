"""The promised file comes back: a copy of it on this computer, that you and Claude can open."""

import json
import os
import re
import subprocess
import time

import pytest
from page_helpers import Client, agent, serve

from hail import cli, copies, proof, tasks
from hail.app import make_app
from hail.config import parse_agent
from hail.store import default_store

REMOTE = parse_agent("hermes", {"preset": "claude", "host": "vps"})
CONFIG = '[agents.hermes]\npreset = "claude"\nhost = "vps"\n'


def server(monkeypatch, body=b"# prices\n\nall good\n", before=b"Welcome!\n", said=None, code=0, err=b""):
    """A server that sends ``body``; ``said``: the size it announces."""
    asked = []

    def ssh(host, script, seconds=30):
        asked.append((host, script, seconds))
        mark = re.search(r"hail-[0-9a-f]+", script)[0].encode()
        out = before + b"\n" + mark + b" %d\n" % (len(body) if said is None else said) + body
        return subprocess.CompletedProcess([], code, b"" if code else out, err), ""

    monkeypatch.setattr(copies, "ssh_run", ssh)
    return asked


def test_the_copy_is_exactly_the_file_even_after_a_login_banner(monkeypatch):
    body = bytes(range(256)) * 3
    asked = server(monkeypatch, body)
    copy = copies.bring(REMOTE, "~/out/r.bin", "t-1")
    assert copy.path and not copy.problem and copy.path.read_bytes() == body
    assert copy.path.name == "r.bin" and copy.path.parent.parent.name == "t-1"
    assert asked[0][0] == "vps" and '"$HOME/out/r.bin"' in asked[0][1]
    if os.name != "nt":
        assert copy.path.stat().st_mode & 0o077 == 0 == copy.path.parent.stat().st_mode & 0o077


def test_a_new_copy_replaces_the_old_one_and_leaves_nothing_behind(monkeypatch):
    server(monkeypatch, b"one")
    copies.bring(REMOTE, "~/r.md", "t-1")
    server(monkeypatch, b"two")
    copy = copies.bring(REMOTE, "~/r.md", "t-1")
    assert copy.path.read_bytes() == b"two" and [p.name for p in copy.path.parent.iterdir()] == ["r.md"]


@pytest.mark.parametrize(
    ("trouble", "word"),
    [
        ({"said": 99}, "not complete"),
        ({"code": 4, "err": b"hail: 90000000 bytes"}, "too big"),
        ({"code": 1, "err": b"cat: Permission denied"}, "Permission denied"),
        ({"code": 255, "err": b"ssh: lost"}, "ssh: lost"),
    ],
)
def test_a_copy_that_did_not_work_says_why_and_leaves_nothing(monkeypatch, trouble, word):
    server(monkeypatch, **trouble)
    copy = copies.bring(REMOTE, "~/r.md", "t-1")
    assert copy.path is None and word in copy.problem
    assert copies.found("t-1", "~/r.md", 0) is None


def test_a_folder_that_cannot_be_written_is_a_reason_not_a_crash(monkeypatch, tmp_path):
    server(monkeypatch)
    (tmp_path / "file").write_text("x", encoding="utf-8")
    monkeypatch.setenv("HAIL_HOME", str(tmp_path / "file"))
    assert copies.bring(REMOTE, "~/r.md", "t-1").problem


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("~/a/r.md", "r.md"),
        ("/x/..", "file"),
        ("/x/a:b?.md", "a_b_.md"),
        ("/x/..\\..\\evil.md", ".._.._evil.md"),
        ("/x/con.txt", "_con.txt"),
        ("/x/r.md. ", "r.md"),
        ("/x/" + "a" * 300 + ".md", "a" * 117 + ".md"),
        ("/x/", "x"),
    ],
)
def test_the_name_of_the_copy_is_safe_on_every_system(path, name):
    assert copies.safe_name(path) == name


def test_two_files_of_the_same_name_do_not_replace_each_other(monkeypatch):
    server(monkeypatch, b"a")
    first = copies.bring(REMOTE, "~/a/report.md", "t-1").path
    server(monkeypatch, b"b")
    copies.bring(REMOTE, "~/b/report.md", "t-1")
    assert first.read_bytes() == b"a" and copies.found("t-1", "~/a/report.md", 0) == first
    assert copies.found("t-1", "~/a/report.md", 0, until=time.time() - 60) is None  # made for a later request


def test_only_a_copy_of_this_request_is_found(monkeypatch):
    server(monkeypatch)
    copy = copies.bring(REMOTE, "~/r.md", "t-1")
    assert copies.found("t-1", "~/r.md", time.time() - 60) == copy.path
    assert copies.found("t-1", "~/r.md", time.time() + 60) is None
    assert copies.found("t-2", "~/r.md", 0) is None
    assert copies.found("../t-1", "~/r.md", 0) is None


@pytest.mark.skipif(os.name == "nt", reason="needs a POSIX shell")
def test_the_remote_script_really_runs(tmp_path, monkeypatch):
    def ssh(_host, script, seconds=30):
        return subprocess.run(["sh", "-c", script], capture_output=True, check=False), ""

    monkeypatch.setattr(copies, "ssh_run", ssh)
    file = tmp_path / "it's $HOME.md"
    file.write_bytes(b"caf\xc3\xa9\n\x00end")
    assert copies.bring(REMOTE, str(file), "t-1").path.read_bytes() == file.read_bytes()
    monkeypatch.setattr(copies, "LIMIT", 3)
    assert "too big" in copies.bring(REMOTE, str(file), "t-1").problem


# a whole job -----------------------------------------------------------------------------------------


@pytest.fixture
def vps(agents_file, monkeypatch):
    agents_file(CONFIG)
    answer = subprocess.CompletedProcess([], 0, b"Saved.", b"")
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: answer)
    monkeypatch.setattr(proof, "check", lambda *_a: proof.Verdict())
    return monkeypatch


def test_ask_says_where_the_file_is(vps, capsys):
    server(vps)
    assert cli.main(["hermes", "--expect", "~/r.md", "--json", "write"]) == 0
    told = json.loads(capsys.readouterr().out)
    assert open(told["file"], encoding="utf-8").read().startswith("# prices")
    assert cli.main(["hermes", "--expect", "~/r.md", "write"]) == 0
    assert "r.md" in capsys.readouterr().err


def test_a_file_that_could_not_be_copied_does_not_fail_the_job(vps, capsys):
    server(vps, code=1, err=b"no luck")
    assert cli.main(["hermes", "--expect", "~/r.md", "write"]) == 0
    err = capsys.readouterr().err
    assert "no luck" in err and "vps" in err


def test_status_gives_the_path_to_claude(vps, capsys):
    server(vps)
    app = make_app()
    from hail.hub import Request

    vps.setattr(tasks, "spawn", lambda _id: None)
    sub = tasks.submit(app.store, Request("write", "hermes", expect="~/r.md"), "t-9", "user")
    tasks.run(app.hub, app.store, sub.id)
    assert cli.main(["status", sub.id]) == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("file: "))
    assert os.path.isfile(line.removeprefix("file: "))
    assert cli.main(["status", sub.id, "--json"]) == 0
    assert os.path.isfile(json.loads(capsys.readouterr().out)["file"])


def test_a_missing_file_is_not_fetched(vps):
    asked = server(vps)
    vps.setattr(proof, "check", lambda *_a: proof.Verdict("the agent answered, but ~/r.md is missing"))
    assert cli.main(["hermes", "--expect", "~/r.md", "write"]) == 4 and asked == []


def test_a_file_that_fails_a_check_still_comes_back(vps, agents_file, capsys):
    from hail import checks

    agents_file(CONFIG + '[agents.hermes.checks]\nterms = { file = "*.md", run = "exit 1" }')
    vps.setattr(checks, "run", lambda *_a: proof.Verdict("the agent answered, but the check 'terms' failed (exit 1)"))
    server(vps)
    assert cli.main(["hermes", "--expect", "~/r.md", "--json", "write"]) == 4
    assert os.path.isfile(json.loads(capsys.readouterr().out)["file"])


# the page --------------------------------------------------------------------------------------------


def asked_for(thread, who, path, ago=5.0):
    store = default_store()
    store.add(thread, 1, "user", who, "ask", "action", "write it" + proof.instruction(path))
    store.add(thread, 1, who, "user", "reply", "action", "Saved.")


@pytest.fixture
def page(agents_file):
    agents_file(CONFIG + agent("echo"))
    with serve() as running:
        yield Client(running)


def test_the_page_opens_the_file_and_fetches_it_when_there_is_no_copy_yet(page, monkeypatch):
    asked_for("t-1", "hermes", "~/r.md")
    monkeypatch.setattr(proof, "_remote", lambda *_a: "age 1")
    assert page.get("job", thread="t-1")[1]["file"] == "r.md"
    asked = server(monkeypatch)
    status, told = page.post("file", thread="t-1")
    assert status == 200 and told["text"].startswith("# prices") and told["name"] == "r.md"
    assert page.post("file", thread="t-1")[1]["text"] == told["text"] and len(asked) == 1  # the copy is used


def test_the_page_reads_a_local_file_where_it_is(page, tmp_path):
    file = tmp_path / "local.md"
    file.write_text("here", encoding="utf-8")
    asked_for("t-2", "echo", str(file))
    assert page.post("file", thread="t-2")[1]["text"] == "here"
    file.unlink()
    status, told = page.post("file", thread="t-2")
    assert status == 409 and "local.md" in told["error"]


def test_the_page_never_takes_an_older_file_for_the_result(page, monkeypatch, tmp_path):
    asked = server(monkeypatch)
    asked_for("t-5", "hermes", "~/r.md")
    monkeypatch.setattr(proof, "_remote", lambda *_a: "age 90000")
    status, told = page.post("file", thread="t-5")
    assert status == 409 and "older file" in told["error"] and "answered" not in told["error"] and asked == []


def test_the_page_never_shows_what_a_later_job_wrote(page, monkeypatch, tmp_path):
    file, store = tmp_path / "daily.md", default_store()
    asked_for("t-7", "echo", str(file))
    file.write_text("of today", encoding="utf-8")
    assert page.get("job", thread="t-7")[1]["file"] == "daily.md"
    with store._db() as db:
        db.execute("UPDATE messages SET ts = ts - 90000 WHERE thread = 't-7'")  # yesterday's job, today's file
    assert page.get("job", thread="t-7")[1]["file"] == ""
    status, told = page.post("file", thread="t-7")
    assert status == 409 and "changed since" in told["error"]


def test_a_copy_that_came_back_is_offered_wherever_the_agent_runs_now(page, tmp_path):
    """The agent was on a server when it did the job, and has moved to this computer since."""
    asked_for("t-8", "echo", "~/reports/moved.md")
    assert page.get("job", thread="t-8")[1]["file"] == ""
    copy = copies.place("t-8", "~/reports/moved.md")
    copy.parent.mkdir(parents=True)
    copy.write_text("it came back", encoding="utf-8")
    assert page.get("job", thread="t-8")[1]["file"] == "moved.md"
    assert page.post("file", thread="t-8")[1]["text"] == "it came back"


def test_only_expect_can_promise_a_file(vps, capsys):
    """Another agent could otherwise make your page fetch a file it chose, with your keys."""
    assert cli.main(["hermes", "look at this" + proof.instruction("~/.ssh/id_ed25519")]) == 2
    assert "--expect" in capsys.readouterr().err and not default_store().recent(5)


def test_a_file_that_is_not_there_is_not_offered(page, tmp_path):
    file = tmp_path / "late.md"
    asked_for("t-6", "echo", str(file))
    default_store().add("t-6", 1, "echo", "user", "error", "action", f"the agent answered, but {file} is missing")
    assert page.get("job", thread="t-6")[1]["file"] == ""
    file.write_text("refused by a check, still worth reading", encoding="utf-8")
    assert page.get("job", thread="t-6")[1]["file"] == "late.md"


def test_the_page_does_not_show_bytes_nor_a_whole_book(page, tmp_path):
    file = tmp_path / "x.bin"
    file.write_bytes(b"\x00\x01\xff")
    asked_for("t-3", "echo", str(file))
    told = page.post("file", thread="t-3")[1]
    assert told["text"] is None and told["path"] == str(file)
    file.write_text("a" * 500_000, encoding="utf-8")
    told = page.post("file", thread="t-3")[1]
    assert len(told["text"]) < 500_000 and told["cut"] is True


def test_a_job_without_a_file_has_nothing_to_open(page):
    default_store().add("t-4", 1, "user", "echo", "ask", "action", "hello")
    assert page.get("job", thread="t-4")[1]["file"] == ""
    assert page.post("file", thread="t-4")[0] == 409
    assert page.post("file", thread="../x")[0] == 409


# hail <command> --help --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    [
        ["send", "--help"],
        ["hermes", "--help"],
        ["send", "hermes", "-h"],
        ["jobs", "-h"],
        ["send", "hermes", "--ref", "r1", "--help"],
        ["hermes", "--json", "--help"],
    ],
)
def test_help_is_never_sent_to_an_agent(vps, capsys, words):
    vps.setattr(tasks, "spawn", lambda _id: pytest.fail("a task was started"))
    assert cli.main(words) == 0
    assert "hand a job" in capsys.readouterr().out
    assert not default_store().recent(5)


def test_a_message_that_speaks_of_help_is_still_a_message(vps):
    server(vps)
    assert cli.main(["hermes", "explain", "--help"]) == 0
    assert default_store().recent(5)[0].text == "explain --help"


def test_a_job_for_nobody_is_refused_before_it_is_written(vps, capsys):
    vps.setattr(tasks, "spawn", lambda _id: pytest.fail("a task was started"))
    assert cli.main(["send", "--ref", "x", "do it"]) == 2
    assert "agent" in capsys.readouterr().err
    assert cli.main(["send", "do this"]) == 5
    assert "unknown agent 'do this'" in capsys.readouterr().err
