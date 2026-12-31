import json
import sys

import pytest
from page_helpers import Client, agent, serve

from hail import runner
from hail.config import load_config
from hail.page import agents
from hail.store import default_store


@pytest.fixture
def page(agents_file):
    agents_file(agent("echo", more='aliases = ["bob"]\n[agents.echo.checks]\nt = "true"\n'))
    with serve() as running:
        yield Client(running)


class Done:
    def __init__(self, out="", code=0, err=""):
        self.stdout, self.returncode, self.stderr = out.encode(), code, err.encode()


def test_the_page_opens_before_there_is_an_agent():
    with serve() as running:
        state = Client(running).get("state")[1]
    assert state["agents"] == [] and state["wrong"] == "" and state["first"] == "" and state["feeds"] is False


def test_a_broken_agents_file_is_said_and_the_jobs_stay(agents_file):
    agents_file("[agents.x\n")
    default_store().add("t-1", 1, "user", "x", "ask", "action", "still here")
    with serve() as running:
        state = Client(running).get("state")[1]
    assert "invalid TOML" in state["wrong"] and len(state["jobs"]) == 1


def test_an_agent_as_the_page_shows_it(page):
    default_store().add("t-1", 1, "user", "echo", "ask", "action", "x")
    shown = page.get("state")[1]["agents"][0]
    assert (shown["name"], shown["host"], shown["calls_today"], shown["always_checked"]) == ("echo", "", 1, True)
    assert shown["checks"] == [{"name": "t", "file": ""}] and shown["aliases"] == ["bob"]


def test_health_is_free_and_a_test_really_asks(page):
    assert page.post("health", agent="echo")[1]["state"] == "new"
    assert default_store().asks_to("echo", 0) == 0
    page.post("remove", agent="echo")
    assert page.post("health", agent="echo")[0] == 409


def test_a_test_is_one_real_message(agents_file):
    agents_file(agent("echo"))
    with serve() as running:
        assert Client(running).post("health", agent="echo", ask=True)[1]["state"] == "ok"
    assert default_store().asks_to("echo", 0) == 1


def test_adding_and_removing_an_agent(page):
    status, state = page.post("add", name="Rev", preset="claude", host="", bin="/opt/claude")
    assert status == 200 and [a["name"] for a in state["agents"]] == ["echo", "rev"]
    assert load_config().agents["rev"].variables["bin"] == "/opt/claude"
    assert page.post("add", name="far", preset="hermes", host="me@vps")[0] == 200
    assert load_config().agents["far"].host == "me@vps"
    assert page.post("add", name="mine", preset="command", command="x --y")[0] == 200
    assert [a["name"] for a in page.post("remove", agent="echo")[1]["agents"]] == ["rev", "far", "mine"]


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ({"name": "bob", "preset": "claude"}, "alias"),
        ({"name": "echo", "preset": "claude"}, "already exists"),
        ({"name": "open", "preset": "claude"}, "invalid agent name"),
        ({"name": "x", "preset": "nope"}, "what kind"),
        ({"name": "x", "preset": "command"}, "needs a 'command'"),
        ({"name": "x", "preset": "claude", "host": "-oProxyCommand=x"}, "not a server name"),
        ({"name": "x", "preset": "claude", "bin": "a\n[policy]"}, "one line"),
        ({"name": "x", "preset": "claude", "model": 3}, "one line"),
    ],
)
def test_an_agent_that_cannot_be_added(page, body, said):
    status, answer = page.post("add", **body)
    assert status == 409 and said in answer["error"]
    assert list(load_config().agents) == ["echo"]


def test_what_is_installed_here_is_proposed_once(page, monkeypatch):
    monkeypatch.setattr(agents.shutil, "which", lambda p: f"/bin/{p}" if p in ("claude", "codex") else None)
    monkeypatch.setattr(agents, "ssh_hosts", lambda: ["vps"])
    page.post("add", name="codex", preset="command", command="x")
    page.post("add", name="mine", preset="claude")
    found = page.get("nearby")[1]
    assert [(f["preset"], f["name"]) for f in found["here"]] == [("codex", "codex-2")] and found["hosts"] == ["vps"]


def test_looking_on_a_server_starts_nothing_there(page, monkeypatch):
    asked = []

    def ssh(host, script):
        asked.append((host, script))
        return Done("Welcome!\nhail:hermes:/home/me/.local/bin/hermes\nhail:claude:alias x\nhail:rm:/bin/rm\n"), ""

    monkeypatch.setattr(agents, "ssh_run", ssh)
    found = page.post("look", host="vps")[1]["found"]
    assert found == [
        {"preset": "hermes", "label": "Hermes", "name": "hermes", "bin": "/home/me/.local/bin/hermes", "host": "vps"}
    ]
    assert "command -v" in asked[0][1]
    page.post("add", **{k: found[0][k] for k in ("name", "preset", "host", "bin")})
    assert page.post("look", host="vps")[1]["found"] == []


def test_a_server_that_does_not_answer(page, monkeypatch):
    monkeypatch.setattr(agents, "ssh_run", lambda *_: (Done(code=255, err="Permission denied"), ""))
    assert "Permission denied" in page.post("look", host="vps")[1]["error"]
    monkeypatch.setattr(agents, "ssh_run", lambda *_: (None, "ssh vps: timeout"))
    assert "timeout" in page.post("look", host="vps")[1]["error"]
    for host in ("", "local", "-oProxyCommand=x", "a b"):
        assert page.post("look", host=host)[0] == 409


def test_the_servers_of_the_ssh_settings(tmp_path):
    path = tmp_path / "config"
    path.write_text('Host vps pi\n  HostName 1.2.3.4\nHost *\nhost="nas" # home\nHost !no web-?\n', encoding="utf-8")
    assert agents.ssh_hosts(path) == ["vps", "pi", "nas"]
    assert agents.ssh_hosts(tmp_path / "none") == []


def test_reports_and_plans_of_an_agent(agents_file, tmp_path):
    feed = tmp_path / "feed.py"
    feed.write_text(
        "import json, os\n"
        "a = json.loads(os.environ['HAIL_FEED_ARGS'])\n"
        "jobs = [{'id': 'j', 'name': 'nightly', 'schedule': '0 3 * * *', 'next_run': '2030-01-01T03:00:00Z'}]\n"
        "box = [{'id': 'j/1.md', 'job': 'j', 'job_name': 'nightly', 'created': '2026-01-01T03:00:00Z'}]\n"
        "print(json.dumps({'jobs': jobs, 'inbox': box, 'read': {'text': 'all \\x1b[31mgood'}}[a[0]]))\n",
        encoding="utf-8",
    )
    command = f'"{sys.executable}" -I "{feed}"'
    agents_file(agent("cron", more=f"feed_command = {json.dumps(command)}"))
    with serve() as running:
        page = Client(running)
        assert page.get("state")[1]["feeds"] is True
        planned = page.get("planned")[1]["items"][0]
        assert planned["name"] == "nightly" and planned["active"] and planned["next"] > planned["last"] == 0
        assert planned["problem"] == ""
        assert not page.get("inbox")[1]["items"][0]["seen"]
        assert page.post("read", agent="cron", id="j/1.md")[1]["text"] == "all good"
        assert page.get("inbox")[1]["items"][0]["seen"]
        assert page.post("clear")[1]["errors"] == []
        assert page.post("read", agent="cron", id="../../etc")[0] == 409


def test_the_runner_is_the_one_everything_else_uses():
    assert agents.ssh_run is runner.ssh_run
