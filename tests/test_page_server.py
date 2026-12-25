"""The door of the page: who may ask, and what a broken question gets."""

import json

import pytest
from page_helpers import Client, serve

from hail import cli
from hail.errors import HailError
from hail.page import launch, server
from hail.store import default_store


@pytest.fixture
def page():
    with serve() as running:
        yield Client(running)


def test_the_page_opens_without_the_key_and_says_nothing_else(page):
    status, body, headers = page.raw("GET", "/", X_Hail_Key=None)
    assert status == 200 and b"hail" in body
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert page.raw("GET", "/api/state", X_Hail_Key=None)[0] == 403


@pytest.mark.parametrize(
    "headers",
    [
        {"X_Hail_Key": "wrong"},
        {"X_Hail_Key": "é"},
        {"Host": "evil.example"},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Content_Type": "text/plain"},
    ],
)
def test_another_site_cannot_ask_anything(page, headers):
    assert page.raw("POST", "/api/close", b'{"thread": "t-1"}', **headers)[0] == 403


def test_the_page_itself_is_not_given_to_another_host_name(page):
    assert page.raw("GET", "/", Host="evil.example", X_Hail_Key=None)[0] == 403


@pytest.mark.parametrize("path", ["/api/nope", "/api/send", "/../cli.py", "/%2e%2e/cli.py", "/jobs.py"])
def test_an_unknown_address_reads_nothing(page, path):
    assert page.raw("GET", path)[0] == 404


@pytest.mark.parametrize("body", [b"", b"[]", b"{", b"\xff"])
def test_a_broken_question_is_refused(page, body):
    assert page.raw("POST", "/api/send", body)[0] == 400


def test_a_huge_question_is_not_read(page):
    assert page.raw("POST", "/api/send", b"{}", Content_Length="99999999")[0] == 400
    assert page.raw("POST", "/api/send", b"{}", Content_Length="-1")[0] == 400


def test_a_field_of_the_wrong_kind_is_refused(page):
    assert page.post("send", agent=3, message="x")[0] == 409
    assert page.post("send", agent="a", message="x" * 500_000)[0] == 409


def test_a_bug_is_said_to_the_page(page, monkeypatch, capsys):
    page.site.questions["stamp"] = lambda _: 1 / 0
    status, answer = page.get("stamp")
    assert status == 500 and "ZeroDivisionError" in answer["error"]
    assert "Traceback" in capsys.readouterr().err


def test_a_long_answer_is_sent_smaller(page):
    page.site.questions["stamp"] = lambda _: {"x": "a" * 50_000}
    status, body, headers = page.raw("GET", "/api/stamp", Accept_Encoding="gzip")
    assert headers["Content-Encoding"] == "gzip" and len(body) < 5_000


def test_a_port_already_taken_is_said_in_words(page):
    with pytest.raises(HailError, match="--port"):
        server.Site(default_store(), "", int(page.host.split(":")[1]))


# the command -------------------------------------------------------------------------------------------


class Closed:
    """A page that somebody closes at once."""

    def __init__(self, monkeypatch):
        self.opened: list[str] = []
        monkeypatch.setattr("webbrowser.open", self.opened.append)
        monkeypatch.setattr(server.Running, "wait", lambda _: None)


def test_hail_alone_in_a_terminal_opens_the_page(monkeypatch, capsys):
    seen = Closed(monkeypatch)
    monkeypatch.setattr(launch, "by_hand", lambda: True)
    assert cli.main([]) == 0
    assert seen.opened and seen.opened[0].startswith("http://127.0.0.1:") and "#ticket=" in seen.opened[0]
    assert "Ctrl+C" in capsys.readouterr().out


def test_hail_alone_in_a_script_prints_the_help(monkeypatch, capsys):
    seen = Closed(monkeypatch)
    assert cli.main([]) == 0
    assert not seen.opened and "hail open" in capsys.readouterr().out


def test_an_agent_cannot_open_the_page(monkeypatch, capsys):
    seen = Closed(monkeypatch)
    monkeypatch.setenv("HAIL_SELF", "hermes")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    assert not launch.by_hand()
    assert cli.main(["open"]) == 7
    assert not seen.opened and "for a person" in capsys.readouterr().err


def test_no_browser_only_gives_the_address(monkeypatch, capsys):
    seen = Closed(monkeypatch)
    assert cli.main(["open", "--no-browser", "--port", "0"]) == 0
    assert not seen.opened and "#key=" in capsys.readouterr().out


def test_on_a_server_it_says_how_to_reach_it(monkeypatch, capsys):
    seen = Closed(monkeypatch)
    monkeypatch.setenv("SSH_CONNECTION", "1.2.3.4 1 5.6.7.8 22")
    assert cli.main(["open"]) == 0
    assert not seen.opened and "ssh -L" in capsys.readouterr().out


@pytest.mark.parametrize("words", [["--port"], ["--port", "x"], ["--port", "70000"], ["now"]])
def test_open_with_a_wrong_option(words, capsys):
    assert cli.main(["open", *words]) == 2
    assert "hail open" in capsys.readouterr().err


def test_the_page_is_part_of_the_package():
    names = set(server.load_page())
    assert "index.html" in names
    assert json.dumps(sorted(names))
