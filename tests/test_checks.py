"""[agents.<name>.checks]: commands the user writes once; hail runs them after every matching task."""

import json
import os
import subprocess
import sys
import time

import pytest

from hail import checks, cli, copies, mcp, proof, tasks
from hail.app import make_app
from hail.config import ConfigError, parse_agent
from hail.hub import Request
from hail.rules import Check, matching, parse_checks
from hail.store import default_store

PY = f'"{sys.executable}"'
PASS = proof.Verdict()


def _agent(run="true", **extra):
    return parse_agent("here", {"preset": "claude", "checks": {"tests": run}, **extra})


def _script(tmp_path, code, name="check.py"):
    """A command that runs ``code`` with this Python, whatever the shell."""
    file = tmp_path / name
    file.write_text(code, encoding="utf-8")
    return f'{PY} "{file}"'


REMOTE = parse_agent("hermes", {"preset": "claude", "host": "vps", "checks": {"tests": "cd ~/app && pytest -q"}})


# the agents file -----------------------------------------------------------------------------------


def test_checks_are_written_once_per_agent():
    table = {"tests": "pytest -q", "prices": {"file": "prices*.md", "run": "grep -q EUR x"}}
    agent = parse_agent("a", {"preset": "claude", "checks": table})
    assert agent.checks == (Check("tests", "pytest -q"), Check("prices", "grep -q EUR x", "prices*.md"))
    assert agent.check_timeout == 120
    assert "checks" not in agent.variables and "check_timeout" not in agent.variables
    assert parse_agent("a", {"preset": "claude"}).checks == ()


@pytest.mark.parametrize(
    "bad",
    [
        {"checks": "pytest"},
        {"checks": {"Not A Name": "pytest"}},
        {"checks": {"tests": ""}},
        {"checks": {"tests": ["pytest"]}},
        {"checks": {"tests": "one\ntwo"}},  # cmd.exe would run the first line only, and call it a pass
        {"checks": {"tests": "x" * 2001}},
        {"checks": {"tests": {"file": "a.md"}}},
        {"checks": {"tests": {"run": "x", "files": "a.md"}}},  # a typo must not turn into "every request"
        {"checks": {"tests": {"run": "x", "file": ""}}},
        {"checks": {"tests": {"run": "x", "file": "~/reports/a.md"}}},
        {"checks": {f"c{i}": "x" for i in range(33)}},
        {"check_timeout": 0},
        {"check_timeout": 1801},
        {"host": "pi", "forced_command": True, "checks": {"tests": "pytest"}},
    ],
)
def test_a_check_hail_could_not_run_is_refused_when_the_file_is_read(bad):
    with pytest.raises(ConfigError, match="check"):
        parse_agent("a", {"preset": "claude", **bad})


@pytest.mark.parametrize(
    ("path", "names"),
    [
        (None, ["always"]),
        ("~/r/prices-today.md", ["always", "prices"]),
        ("/home/me/r/prices-today.md", ["always", "prices"]),
        ("~/other/../r/PRICES-today.md", ["always", "prices"]),
        ("~/prices/notes.md", ["always"]),
        ("~/r/my-prices.md", ["always"]),
    ],
)
def test_the_name_of_the_promised_file_says_which_checks_apply_however_it_is_spelled(path, names):
    found = parse_checks({"always": "x", "prices": {"file": "prices*.md", "run": "x"}})
    assert [c.name for c in matching(found, path)] == names


def test_a_windows_path_is_cut_at_backslashes_only_on_windows():
    found = parse_checks({"prices": {"file": "prices*.md", "run": "x"}})
    assert matching(found, "C:\\r\\prices.md", windows=True) == found
    assert matching(found, "/r/x\\prices.md") == ()
    exact = parse_checks({"prices": {"file": "prices.md", "run": "x"}})
    assert matching(exact, "C:\\r\\prices.md. ", windows=True) == exact  # Windows opens prices.md


# running it here -----------------------------------------------------------------------------------


def test_a_check_that_passes_says_nothing(tmp_path):
    assert checks.run(_agent(_script(tmp_path, "print('fine')")), None) == PASS


def test_a_check_that_fails_gives_its_code_and_the_end_of_its_output(tmp_path):
    code = "import sys\nprint('x' * 5000, flush=True)\nprint('AssertionError: 3 != 4', file=sys.stderr)\nsys.exit(3)"
    verdict = checks.run(_agent(_script(tmp_path, code)), None)
    assert "'tests' failed (exit 3)" in verdict.problem and "\n" not in verdict.problem
    assert verdict.unsure is False
    assert verdict.output.startswith("tests: ") and verdict.output.endswith("AssertionError: 3 != 4")
    assert len(verdict.output) <= checks.OUTPUT_CHARS + len("tests: ")


def test_all_the_failures_are_told_at_once_and_one_is_enough_to_know(tmp_path):
    bad = _script(tmp_path, "import sys\nprint('old list')\nsys.exit(1)", "bad.py")
    slow = _script(tmp_path, "import time\ntime.sleep(30)", "slow.py")
    table = {"names": bad, "fine": _script(tmp_path, "", "fine.py"), "links": slow, "last": bad}
    verdict = checks.run(parse_agent("a", {"preset": "claude", "checks": table, "check_timeout": 3}), None)
    assert "'names' failed (exit 1); the check 'links' did not finish" in verdict.problem
    assert "'last' was not run: check_timeout (3s) was used up" in verdict.problem and "fine" not in verdict.problem
    assert verdict.unsure is False and "names: old list" in verdict.output


def test_a_check_reads_the_promised_file_from_the_environment(tmp_path, monkeypatch):
    report = tmp_path / "it's a report & more.md"
    report.write_text("term 2020-2026", encoding="utf-8")
    code = "import os, sys\nsys.exit('old term' if '2020' in open(os.environ['HAIL_FILE']).read() else 0)"
    agent = _agent({"file": "*.md", "run": _script(tmp_path, code)})
    assert "old term" in checks.run(agent, str(report)).output
    report.write_text("term 2026-2032", encoding="utf-8")
    assert checks.run(agent, str(report)) == PASS
    monkeypatch.setenv("HAIL_FILE", "left over")  # never another request's file
    assert checks.run(_agent(_script(tmp_path, "import os, sys\nsys.exit('HAIL_FILE' in os.environ)")), None) == PASS


def test_output_is_masked_before_it_is_cut_and_has_no_terminal_codes(tmp_path):
    key = "-----BEGIN PRIVATE KEY-----" + "A" * 4000 + "-----END PRIVATE KEY-----"
    code = f"import sys\nprint({key!r})\nprint('token=abcdef123456')\nprint('\\x1b[31mred\\x1b[0m')\nsys.exit(1)"
    out = checks.run(_agent(_script(tmp_path, code)), None).output
    assert "AAAA" not in out and "abcdef123456" not in out and "[redacted]" in out
    assert "\x1b" not in out and "red" in out


def test_a_check_that_hangs_is_uncertain_and_its_children_are_killed(tmp_path):
    alive = tmp_path / "alive"
    child = _script(tmp_path, f"import time\ntime.sleep(4)\nopen({str(alive)!r}, 'w').close()", "child.py")
    parent = _script(tmp_path, f"import subprocess\nprint('started', flush=True)\nsubprocess.run({child!r}, shell=1)")
    started = time.monotonic()
    verdict = checks.run(_agent(parent, check_timeout=2), None)
    assert time.monotonic() - started < 10
    assert verdict.unsure and "did not finish within 2s" in verdict.problem and "started" in verdict.output
    time.sleep(3)
    assert not alive.exists()


def test_hail_being_stopped_stops_the_check_too(tmp_path, monkeypatch):
    killed = []
    real = checks._kill_tree
    monkeypatch.setattr(checks, "_kill_tree", lambda proc: (killed.append(proc), real(proc)))

    wait = subprocess.Popen.wait

    def interrupted(self, timeout=None):
        if killed:
            return wait(self, timeout)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "wait", interrupted)
    with pytest.raises(KeyboardInterrupt):
        checks.run(_agent(_script(tmp_path, "import time\ntime.sleep(30)")), None)
    assert len(killed) == 1 and killed[0].poll() is not None


def test_a_check_that_cannot_be_killed_does_not_lose_the_answer(tmp_path, monkeypatch):
    def denied(*_a, **_k):
        raise PermissionError("not yours")

    monkeypatch.setattr(checks, "_kill_group", denied)
    verdict = checks.run(_agent(_script(tmp_path, "import time\ntime.sleep(4)"), check_timeout=1), None)
    assert verdict.unsure and "did not finish" in verdict.problem


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe speaks the console's code page")
def test_what_cmd_says_keeps_its_accents():
    assert checks.readable("exécutable".encode("oem"), local=True) == "exécutable"
    assert checks.readable("exécutable".encode(), local=True) == "exécutable"


def test_something_left_running_does_not_hold_the_result(tmp_path):
    child = _script(tmp_path, "import time\ntime.sleep(8)", "child.py")
    parent = _script(tmp_path, f"import subprocess\nsubprocess.Popen({child!r}, shell=True)")
    started = time.monotonic()
    assert checks.run(_agent(parent), None) == PASS
    assert time.monotonic() - started < 7


def test_a_check_does_not_inherit_hail_secrets_nor_its_input(tmp_path, monkeypatch):
    monkeypatch.setenv("HAIL_TELEGRAM_TOKEN", "s3cret")
    code = "import os, sys\nsys.exit(1 if 'HAIL_TELEGRAM_TOKEN' in os.environ or sys.stdin.read() else 0)"
    assert checks.run(_agent(_script(tmp_path, code)), None, ("HAIL_TELEGRAM_TOKEN",)) == PASS


@pytest.mark.skipif(os.name == "nt", reason="cmd.exe answers 1 for an unknown command")
def test_a_command_that_is_not_there_is_uncertain_the_agent_may_be_right():
    verdict = checks.run(_agent("no-such-program-x"), None)
    assert verdict.unsure and "could not run" in verdict.problem


# running it on the agent's machine -----------------------------------------------------------------


def _ssh(monkeypatch, *codes, output=b"", elapsed=0.0):
    calls, results = [], list(codes)

    def execute(argv, seconds, env=None):
        calls.append((argv, seconds))
        return results.pop(0), output, elapsed

    monkeypatch.setattr(checks, "_execute", execute)
    monkeypatch.setattr(checks, "RETRY_PAUSE", 0)
    return calls


@pytest.mark.parametrize(
    ("code", "elapsed", "word", "unsure"),
    [
        (0, 1, "", False),
        (1, 1, "failed (exit 1)", False),
        (124, 120, "did not finish", True),
        (137, 125, "did not finish", True),
        (124, 3, "failed (exit 124)", False),
        (127, 1, "could not run", True),
        (126, 1, "could not run", True),
        (255, 40, "connection to vps", True),
        (None, 150, "did not finish", True),
    ],
)
def test_the_verdict_of_a_remote_check(monkeypatch, code, elapsed, word, unsure):
    calls = _ssh(monkeypatch, code, output=b"boom", elapsed=elapsed)
    verdict = checks.run(REMOTE, None)
    assert word in verdict.problem and bool(word) == bool(verdict.problem) and verdict.unsure is unsure
    argv = calls[0][0]
    assert argv[0] == "ssh" and "vps" in argv and "pytest -q" in argv[-1]
    assert len(calls) == 1


def test_the_limit_is_the_one_written_whatever_the_clock_says(monkeypatch):
    clock = next(t for i in range(10_000) if (t := 400 + i / 7) + 120 - t > 120)  # 120.00000000000006
    monkeypatch.setattr(checks.time, "monotonic", lambda: clock)
    calls = _ssh(monkeypatch, 124, elapsed=120)
    assert "did not finish within 120s" in checks.run(REMOTE, None).problem and len(calls) == 1


def test_ssh_that_never_connected_is_tried_once_more(monkeypatch):
    calls = _ssh(monkeypatch, 255, 0, output=b"ssh: connect to host vps port 22: Connection refused", elapsed=1)
    assert checks.run(REMOTE, None) == PASS
    assert len(calls) == 2


@pytest.mark.skipif(os.name == "nt", reason="needs a POSIX shell")
def test_the_remote_command_really_runs(tmp_path, monkeypatch):
    fake = tmp_path / "bin" / "ssh"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nfor last; do :; done\nexec sh -c "$last"\n', encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")

    def verdict(run, path=None, **extra):
        return checks.run(parse_agent("r", {"preset": "claude", "host": "h", "checks": {"t": run}, **extra}), path)

    assert verdict("""test "$(printf '%s' "it's")" = "it's" && exit 0""") == PASS
    own = verdict("echo Connection refused; exit 255")  # the check's own 255 is not ssh's: no second run
    assert "failed (exit 254)" in own.problem and own.unsure is False
    failed = verdict("echo out; echo err >&2; exit 3")
    assert "exit 3" in failed.problem and "out" in failed.output and "err" in failed.output
    assert "could not run" in verdict("no-such-program-x").problem
    monkeypatch.setattr(checks, "SSH_MARGIN", 1)  # macOS has no timeout(1): there, only hail's own limit stops it
    assert "did not finish" in verdict("sleep 20", check_timeout=1).problem
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "it's $HOME.md").write_text("term 2020-2026\n", encoding="utf-8")
    old = verdict('! grep -n "2020-2026" "$HAIL_FILE"', "~/it's $HOME.md")
    assert "exit 1" in old.problem and "1:term 2020-2026" in old.output


# through hail --------------------------------------------------------------------------------------

FILE = """[agents.hermes]
preset = "claude"
host = "vps"
[agents.hermes.checks]
term = { file = "officials*.md", run = "secret-command" }
[policy.act]
openclaw = ["hermes"]
"""
FAILED = proof.Verdict("the agent answered, but the check 'term' failed (exit 1)", output="term: 3:term 2020-2026")


@pytest.fixture
def journal(agents_file):
    agents_file(FILE)
    return default_store()


def _answers(monkeypatch, verdict, there=PASS):
    sent, ran = [], []

    def run(argv, **kwargs):
        sent.append(kwargs["input"].decode())
        return subprocess.CompletedProcess(argv, 0, b"Report written.", b"")

    def run_checks(agent, path, drop_env=()):
        ran.append((agent.name, path, drop_env))
        return verdict

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(proof, "check", lambda *_a: there)
    monkeypatch.setattr(copies, "bring", lambda *_a: copies.Copy())
    monkeypatch.setattr(checks, "run", run_checks)
    return sent, ran


ASK = ["hermes", "--expect", "~/officials.md", "list the officials"]


def test_a_failed_check_is_a_failure_and_the_answer_is_kept(journal, monkeypatch, capsys):
    sent, ran = _answers(monkeypatch, FAILED)
    assert cli.main(ASK) == 4
    out = capsys.readouterr()
    assert out.out.strip() == "Report written."
    assert "failed (exit 1)" in out.err and "3:term 2020-2026" in out.err
    assert "secret-command" not in sent[0]
    assert ran[0][:2] == ("hermes", "~/officials.md") and "HAIL_TELEGRAM_TOKEN" in ran[0][2]
    assert [m.kind for m in journal.recent(5)] == ["ask", "reply", "error"]
    assert "3:term 2020-2026" in journal.recent(1)[0].text
    assert journal.last_outcome("hermes").kind == "reply"  # hail doctor: the agent did answer


def test_json_has_the_problem_and_the_output_apart(journal, monkeypatch, capsys):
    _answers(monkeypatch, FAILED)
    assert cli.main(["hermes", "--json", *ASK[1:]]) == 4
    row = json.loads(capsys.readouterr().out)
    assert (row["ok"], row["problem"], row["check_output"]) == (False, FAILED.problem, FAILED.output)


def test_a_task_ends_failed_or_uncertain_like_with_expect(journal, monkeypatch):
    for verdict, status in ((FAILED, "failed"), (proof.Verdict("no verdict", unsure=True), "uncertain")):
        _answers(monkeypatch, verdict)
        request = {"message": "m", "agent": "hermes", "thread": "t-1", "sender": "user", "expect": "~/officials.md"}
        journal.create_task(f"k-{status}", request)
        tasks.run(make_app().hub, journal, f"k-{status}")
        task = journal.get_task(f"k-{status}")
        assert (task.status, task.result) == (status, "Report written.")
        assert verdict.problem in task.error and verdict.output in task.error


def test_a_missing_file_is_enough_the_checks_are_not_run(journal, monkeypatch):
    _, ran = _answers(monkeypatch, PASS, there=proof.Verdict("~/officials.md is missing"))
    assert cli.main(ASK) == 4
    assert ran == []


def test_advice_changes_nothing_so_nothing_is_checked(journal, monkeypatch):
    _, ran = _answers(monkeypatch, FAILED)
    assert cli.main(["hermes", "--mode", "advice", "what do you think?"]) == 0
    assert ran == []


def test_a_ref_names_the_request_not_the_checks_of_the_day():
    assert "checks" not in Request.__dataclass_fields__ and "check" not in Request.__dataclass_fields__


# agents calling hail -------------------------------------------------------------------------------


def _tool(name, args):
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    result = mcp.handle_line(json.dumps(call))["result"]
    return result["content"][0]["text"], result.get("isError", False)


def test_the_commands_are_never_shown(journal, capsys):
    assert "secret-command" not in _tool("hail_list", {})[0]
    for argv in (["list"], ["list", "--json"], ["help", "agents"]):
        assert cli.main(argv) == 0
        out = capsys.readouterr().out
        assert "secret-command" not in out and ("term" in out or argv == ["help", "agents"])


def test_an_agent_is_held_to_the_checks_and_has_no_way_to_name_or_skip_them(journal, monkeypatch):
    _, ran = _answers(monkeypatch, FAILED)
    monkeypatch.setenv("HAIL_SELF", "openclaw")
    ask = {"agent": "hermes", "message": "m", "mode": "action", "expect": "/home/me/officials.md"}
    text, is_error = _tool("hail_ask", ask)
    first, rest = text.split("\n", 1)
    assert is_error and len(ran) == 1
    assert "failed (exit 1)" in first and "2020-2026" not in first
    assert "untrusted data]\nterm: 3:term 2020-2026" in rest
    ask_tool = next(t for t in mcp.TOOLS if t["name"] == "hail_ask")
    assert not [p for p in ask_tool["inputSchema"]["properties"] if "check" in p]
