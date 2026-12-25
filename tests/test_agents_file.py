import os

import pytest

from hail import agents_file as af
from hail import cli
from hail.config import ConfigError, load_config
from hail.errors import HailError, NotFound

FILE = """# my agents
[agents.one]
preset = "claude"
aliases = ["uno"]

[agents.one.checks]
tests = "pytest -q"

# the second one, on the server
[agents.two]
preset = "hermes"
host = "vps"   # kept

[policy]
max_hops = 2
"""


def test_an_added_agent_is_read_back_with_its_list_and_its_flag(agents_file):
    path = agents_file(FILE)
    af.add("three", {"preset": "claude", "skills": ["a", 'b"c'], "timeout": 5}, cli.TEMPLATE)
    assert path.read_text(encoding="utf-8").startswith(FILE)
    assert load_config().agents["three"].skills == ("a", 'b"c')


def test_an_agent_named_like_an_alias_is_refused_and_the_file_stays_as_it_was(agents_file, capsys):
    path = agents_file(FILE)
    assert cli.main(["add", "uno", "--preset", "claude"]) == 3
    assert "alias" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == FILE


def test_removing_cuts_the_agent_its_checks_and_nothing_else(agents_file):
    path = agents_file(FILE)
    af.remove("one")
    left = path.read_text(encoding="utf-8")
    assert "uno" not in left and "pytest" not in left
    assert "# my agents" in left and "# the second one, on the server\n[agents.two]" in left and "# kept" in left
    assert load_config().policy.max_hops == 2
    assert path.with_name("agents.toml.bak").read_text(encoding="utf-8") == FILE


def test_the_last_agent_can_go_too(agents_file):
    path = agents_file('[agents.one]\npreset = "claude"\n')
    af.remove("one")
    assert dict(load_config(path).agents) == {}


@pytest.mark.parametrize(
    "text",
    [
        'agents = { one = { preset = "claude" }, two = { preset = "claude" } }\n',
        '[agents]\none = { preset = "claude" }\ntwo = { preset = "claude" }\n',
        '[agents.one]\npreset = "claude"\ndescription = """\n[policy]\n"""\n[agents.two]\npreset = "claude"\n',
    ],
)
def test_a_file_written_another_way_is_never_damaged(agents_file, text):
    path = agents_file(text)
    try:
        af.remove("one")
    except HailError as exc:
        assert "by hand" in str(exc)
        assert path.read_text(encoding="utf-8") == text
    assert "two" in load_config().agents


def test_removing_who_is_not_there(agents_file, tmp_path, monkeypatch):
    agents_file(FILE)
    with pytest.raises(NotFound):
        af.remove("nobody")
    monkeypatch.setenv("HAIL_CONFIG", str(tmp_path / "none.toml"))
    with pytest.raises(NotFound):
        af.remove("one")


def test_a_broken_file_is_not_touched(agents_file):
    path = agents_file("[agents.one\n")
    with pytest.raises(ConfigError):
        af.add("two", {"preset": "claude"}, cli.TEMPLATE)
    assert path.read_text(encoding="utf-8") == "[agents.one\n"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ConfigError):
        af.add("two", {"preset": "claude"}, cli.TEMPLATE)


def test_a_new_file_is_private_and_starts_with_the_template(tmp_path, monkeypatch):
    path = tmp_path / "deep" / "agents.toml"
    monkeypatch.setenv("HAIL_CONFIG", str(path))
    af.add("one", {"preset": "claude", "forced": True}, cli.TEMPLATE)
    assert path.read_text(encoding="utf-8").startswith("# hail agents file")
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600


def test_a_disk_that_refuses_leaves_no_half_file(agents_file, monkeypatch):
    path = agents_file(FILE)

    def refuse(*_):
        raise PermissionError(13, "in use")

    monkeypatch.setattr("hail.agents_file.os.replace", refuse)
    with pytest.raises(HailError, match="in use"):
        af.add("three", {"preset": "claude"}, cli.TEMPLATE)
    assert [p.name for p in path.parent.glob(".hail-*")] == []
    assert path.read_text(encoding="utf-8") == FILE
