"""hail doctor says what is known: the program is there, and how the last ask really ended."""

import json
import subprocess

import pytest
from conftest import FakeProc

from hail import cli, doctor
from hail.store import default_store

HERMES = '[agents.hermes]\npreset = "hermes"\nhost = "vps"\naliases = ["h"]\n'
FOUND = FakeProc(b"/usr/bin/hermes\n")
GATEWAY_DOWN = json.dumps(
    {"ok": False, "error": {"type": "cli_error", "message": "Gateway not reachable at ws://127.0.0.1\nStart it"}},
    indent=2,
)


@pytest.fixture
def hermes(agents_file, fake_run):
    agents_file(HERMES)
    fake_run[1]["proc"] = FOUND
    return fake_run


def say(kind, text="OK", thread="t-1", agent="hermes"):
    default_store().add(thread, 1, agent, "user", kind, "action", text)


def ask(thread="t-1", agent="hermes"):
    default_store().add(thread, 1, "user", agent, "ask", "action", "question")


def test_never_asked_is_not_called_ok(hermes, capsys):
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("new  hermes") and "no answer seen yet on this machine" in out


def test_last_ask_answered(hermes, capsys):
    ask()
    say("reply")
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("ok   hermes") and "/usr/bin/hermes" in out and "answered 0 s ago" in out


def test_program_there_but_last_ask_failed(hermes, capsys):
    ask()
    say("reply")
    ask("t-2")
    say("error", GATEWAY_DOWN, "t-2")
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("??   hermes")
    assert "last ask failed 0 s ago: Gateway not reachable at ws://127.0.0.1 Start it" in out
    assert "hail doctor --ask hermes" in out


def test_uncertain_is_not_an_answer(hermes, capsys):
    ask()
    say("uncertain", "'hermes' did not answer within 420s")
    assert cli.main(["doctor"]) == 1
    assert "did not answer within 420s" in capsys.readouterr().out


def test_missing_expected_file_is_still_an_answer(hermes, capsys):
    """--expect adds an error after the reply: the work failed, the agent did answer."""
    ask()
    say("reply", "Done")
    say("error", "the agent answered, but ~/x.md is missing")
    assert cli.main(["doctor"]) == 0
    assert capsys.readouterr().out.startswith("ok   hermes")


def test_what_the_agent_asks_others_does_not_count(hermes, capsys):
    default_store().add("t-9", 2, "hermes", "claude", "ask", "advice", "help")
    default_store().add("t-9", 2, "hermes", "claude", "refused", "advice", "hops")
    assert cli.main(["doctor"]) == 0
    assert capsys.readouterr().out.startswith("new  hermes")


def test_unreachable_wins_over_an_old_answer(hermes, capsys):
    ask()
    say("reply")
    hermes[1]["proc"] = FakeProc(b"", b"Connection refused", 255)
    assert cli.main(["doctor"]) == 1
    assert capsys.readouterr().out.startswith("FAIL hermes")


def test_terminal_escapes_and_length(hermes, capsys):
    ask()
    say("error", "\x1b[31mred\x1b[0m\x07 " + "x" * 500)
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x07" not in out and len(out) < 400


def test_json_states(hermes, capsys):
    assert cli.main(["doctor", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["ok"] is True and row["state"] == "new" and "last" not in row
    ask()
    say("error", "boom")
    assert cli.main(["doctor", "--json"]) == 1
    row = json.loads(capsys.readouterr().out)
    assert row["ok"] is False and row["state"] == "doubt" and row["problem"] == "boom" and row["last"].endswith("Z")


def test_names_pick_agents(agents_file, fake_run, capsys):
    agents_file(HERMES + '[agents.other]\npreset = "hermes"\nhost = "vps"\n')
    fake_run[1]["proc"] = FOUND
    assert cli.main(["doctor", "h"]) == 0  # an alias works
    out = capsys.readouterr().out
    assert "hermes" in out and "other" not in out
    assert cli.main(["doctor", "nobody"]) == 5
    assert cli.main(["doctor", "--nope"]) == 2


def test_plain_doctor_never_sends_a_message(hermes):
    assert cli.main(["doctor"]) == 0
    assert len(hermes[0]) == 1 and "command -v" in hermes[0][0]["argv"][-1]
    assert default_store().recent(10) == ()


def test_ask_really_asks_in_advice_mode(hermes, capsys):
    ask()
    say("error", "old failure")
    assert cli.main(["doctor", "--ask"]) == 0
    assert capsys.readouterr().out.startswith("ok   hermes")
    sent = [m for m in default_store().recent(10) if m.kind == "ask"][-1]
    assert sent.recipient == "hermes" and sent.mode == "advice"


def test_ask_reports_the_failure(agents_file, monkeypatch, capsys):
    agents_file(HERMES)
    results = [FOUND, subprocess.TimeoutExpired("ssh", 30)]
    monkeypatch.setattr("subprocess.run", lambda *a, **k: _next(results))
    assert cli.main(["doctor", "--ask"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("??   hermes") and "did not answer" in out
    assert "hail doctor --ask" not in out  # it has just been tried


def test_ask_skips_an_agent_that_is_not_there(hermes, capsys):
    hermes[1]["proc"] = FakeProc(b"", b"", 1)
    assert cli.main(["doctor", "--ask"]) == 1
    assert capsys.readouterr().out.startswith("FAIL hermes")
    assert default_store().recent(10) == ()


def test_read_only_agents_may_look_but_not_ask(agents_file, fake_run, monkeypatch, capsys):
    agents_file(HERMES + '[policy]\ncli_access = "read"\n')
    fake_run[1]["proc"] = FOUND
    monkeypatch.setenv("HAIL_SELF", "hermes")
    assert cli.main(["doctor"]) == 0
    assert cli.main(["doctor", "--ask"]) == 7
    assert "hail doctor --ask" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("seconds", "text"), [(0, "0 s"), (59, "59 s"), (60, "1 min"), (7200, "2 h"), (3 * 86400, "3 d"), (-5, "0 s")]
)
def test_age(seconds, text):
    assert doctor.age(seconds) == text


def _next(results):
    result = results.pop(0)
    if isinstance(result, BaseException):
        raise result
    return result
