"""0.8.1: aliases - call an agent by the names you use in conversation."""

import json

import pytest

from hail import cli, mcp, tui_state
from hail.app import make_app
from hail.config import ConfigError, load_config, parse_agent
from hail.store import default_store

CONFIG = """
[agents.pi5claw]
preset = "command"
command = "cat"
aliases = ["piclaw", "PI", "la-maison"]

[agents.hermes]
preset = "command"
command = "cat"
"""


@pytest.fixture
def two(agents_file, fake_run):
    agents_file(CONFIG)


def _recipients():
    return [m.recipient for m in default_store().recent(20) if m.kind == "ask"]


# the setting ---------------------------------------------------------------------------------------


def test_aliases_are_read_lowercase_and_are_not_a_template_variable():
    agent = parse_agent("pi5claw", {"preset": "command", "command": "cat", "aliases": ["PiClaw", "le-pi"]})
    assert agent.aliases == ("piclaw", "le-pi")
    assert "aliases" not in agent.variables


@pytest.mark.parametrize(
    "value",
    ["piclaw", [1], ["le pi"], ["list"], ["pi5claw"], ["x" * 40], [f"a{i}" for i in range(9)]],
)
def test_bad_aliases_are_refused(value):
    with pytest.raises(ConfigError, match="alias"):
        parse_agent("pi5claw", {"preset": "command", "command": "cat", "aliases": value})


def test_an_alias_cannot_be_another_agents_name(agents_file):
    agents_file(CONFIG.replace('"la-maison"', '"hermes"'))
    with pytest.raises(ConfigError, match="hermes"):
        load_config()


def test_two_agents_cannot_share_an_alias(agents_file):
    agents_file(CONFIG + 'aliases = ["piclaw"]\n')
    with pytest.raises(ConfigError, match="piclaw"):
        load_config()


def test_resolve(two):
    cfg = load_config()
    assert cfg.resolve("piclaw") == "pi5claw"
    assert cfg.resolve("PiClaw") == "pi5claw"
    assert cfg.resolve("pi5claw") == "pi5claw"
    assert cfg.resolve(" Hermes ") == "hermes"
    assert cfg.resolve("nobody") == "nobody"
    assert cfg.names() == frozenset({"pi5claw", "hermes", "piclaw", "pi", "la-maison"})


# every way in --------------------------------------------------------------------------------------


def test_cli_by_alias_journals_the_real_name(two, capsys):
    assert cli.main(["piclaw", "hi"]) == 0
    assert _recipients() == ["pi5claw"]


def test_mcp_by_alias(two):
    line = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "hail_ask", "arguments": {"agent": "la-maison", "message": "hi"}},
        }
    )
    result = mcp.handle_line(line)["result"]
    assert not result.get("isError")
    assert _recipients() == ["pi5claw"]


def test_a_council_counts_an_agent_once_whatever_its_name(two, capsys):
    assert cli.main(["council", "--agents", "pi5claw,piclaw", "q"]) == 2
    assert cli.main(["council", "--json", "--agents", "piclaw,hermes", "q"]) == 0
    agents = [a["agent"] for a in json.loads(capsys.readouterr().out)["answers"]]
    assert agents == ["pi5claw", "hermes"]


def test_an_agent_calling_itself_by_alias_is_known_by_its_real_name(two, monkeypatch):
    monkeypatch.setenv("HAIL_SELF", "piclaw")
    assert cli.main(["hermes", "hi"]) == 0
    asks = [m for m in default_store().recent(20) if m.kind == "ask"]
    assert [(m.sender, m.recipient) for m in asks] == [("pi5claw", "hermes")]


def test_the_daily_cap_counts_aliases_and_real_name_together(agents_file, fake_run, capsys):
    agents_file(CONFIG.replace("aliases = [", "max_calls_per_day = 1\naliases = ["))
    assert cli.main(["piclaw", "hi"]) == 0
    assert cli.main(["pi5claw", "hi"]) != 0


def test_telegram_and_tui_accept_aliases(two):
    app = make_app()
    assert "piclaw" in app.config.names()
    name, message = tui_state.address("@piclaw hello", None)
    assert (app.config.resolve(name), message) == ("pi5claw", "hello")


# agents learn them ---------------------------------------------------------------------------------


def test_list_shows_aliases(two, capsys):
    assert cli.main(["list"]) == 0
    assert "aka piclaw, pi, la-maison" in capsys.readouterr().out
    assert cli.main(["list", "--json"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert rows[0]["aliases"] == ["piclaw", "pi", "la-maison"] and "aliases" not in rows[1]


def test_mcp_list_and_agent_guide_show_aliases(two, capsys):
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "hail_list"}})
    text = mcp.handle_line(line)["result"]["content"][0]["text"]
    assert "aliases=piclaw,pi,la-maison" in text
    assert cli.main(["help", "agents"]) == 0
    assert "aka piclaw, pi, la-maison" in capsys.readouterr().out


# review fixes --------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["user", "human", "unknown-agent"])
def test_names_hail_gives_to_senders_are_not_aliases(value):
    with pytest.raises(ConfigError, match="alias"):
        parse_agent("pi5claw", {"preset": "command", "command": "cat", "aliases": [value]})


@pytest.mark.parametrize(
    "rules",
    ['[policy.talk]\npiclaw = ["hermes"]\n', '[policy.act]\nhermes = ["piclaw"]\n'],
)
def test_policy_rules_must_use_real_names(agents_file, rules):
    agents_file(CONFIG + rules)
    with pytest.raises(ConfigError, match="real name 'pi5claw'"):
        load_config()


def test_jobs_and_inbox_accept_an_alias(agents_file):
    from hail.jobs_inbox import feed_agents

    agents_file(CONFIG.replace('command = "cat"\naliases', 'command = "cat"\nfeed_command = "true"\naliases'))
    assert [a.name for a in feed_agents("piclaw")] == ["pi5claw"]
