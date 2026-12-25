import json
import time

import pytest
from page_helpers import Client, agent, serve

from hail import tasks
from hail.page import jobs
from hail.store import default_store


@pytest.fixture
def page(agents_file):
    agents_file(agent("echo") + agent("quiet", more="max_chars = 20") + agent("pinned", more=""))
    with serve() as running:
        yield Client(running)


@pytest.fixture
def held(monkeypatch):
    """Jobs are recorded, and their worker never starts."""
    started: list[str] = []
    monkeypatch.setattr(tasks, "spawn", started.append)
    return started


def row(page, thread):
    return next(j for j in page.get("state")[1]["jobs"] if j["thread"] == thread)


def wait_end(page, thread):
    for _ in range(200):
        if (found := row(page, thread))["state"] != "running":
            return found
        time.sleep(0.1)
    raise AssertionError("still running")


def test_a_job_sent_from_the_page_comes_back(page):
    page.get("state")  # the browser reads the list before anything is sent: what comes after is new
    status, sent = page.post("send", agent="echo", message="hello there", ref="page-1")
    assert status == 200
    ended = wait_end(page, sent["thread"])
    assert (ended["state"], ended["unread"], ended["title"]) == ("done", True, "hello there")
    told = page.get("job", thread=sent["thread"])[1]
    assert [x["kind"] for x in told["lines"]] == ["ask", "reply"]
    assert told["lines"][1]["text"] == "got: hello there" and told["lines"][1]["untrusted"]
    assert told["target"] == "echo" and told["can_repeat"]
    assert not row(page, sent["thread"])["unread"]


def test_a_promised_file_that_is_missing_is_a_failure_with_its_reason(page, tmp_path):
    missing = str(tmp_path / "report.md")
    sent = page.post("send", agent="echo", message="write it", expect=missing)[1]
    ended = wait_end(page, sent["thread"])
    assert ended["state"] == "failed" and "is missing" in ended["note"] and ended["title"] == "write it"
    first = page.get("job", thread=sent["thread"])[1]["lines"][0]
    assert first["text"] == "write it" and first["expect"] == missing
    page.post("again", thread=sent["thread"], ref="page-2")
    wait_end(page, sent["thread"])
    asks = [x for x in page.get("job", thread=sent["thread"])[1]["lines"] if x["kind"] == "ask"]
    assert [(x["text"], x["expect"]) for x in asks] == [("write it", missing)] * 2


def test_the_same_click_twice_starts_one_job(page, held):
    one = page.post("send", agent="echo", message="hi", ref="page-3")[1]
    two = page.post("send", agent="echo", message="hi", ref="page-3")[1]
    assert one == two and len(held) == 1


def test_a_job_just_sent_is_shown_before_the_journal_knows_it(page, held, tmp_path):
    sent = page.post("send", agent="echo", message="hi", expect=str(tmp_path / "x"))[1]
    assert row(page, sent["thread"])["state"] == "running"
    told = page.get("job", thread=sent["thread"])[1]
    assert told["lines"][0]["text"] == "hi" and told["lines"][0]["expect"] and told["target"] == "echo"
    assert page.post("again", thread=sent["thread"])[1]["error"].startswith("it is still working")
    assert page.get("export", thread=sent["thread"])[0] == 409


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ({"agent": "nobody", "message": "x"}, "no agent called"),
        ({"agent": "echo", "message": "  "}, "write what you want"),
        ({"agent": "quiet", "message": "x" * 21}, "20 at most"),
        ({"agent": "echo", "message": "x", "mode": "advice", "expect": "a.md"}, "advice"),
        ({"agent": "echo", "message": "x", "mode": "root"}, "mode must be"),
        ({"agent": "echo", "message": "x", "thread": "../x"}, "name of a job"),
        ({"agent": "echo", "message": "x", "ref": "a b"}, "invalid ref"),
    ],
)
def test_what_cannot_be_sent_is_said_before_anything_leaves(page, held, body, said):
    status, answer = page.post("send", **body)
    assert status == 409 and said in answer["error"]
    assert not held


def test_a_closed_job_takes_no_more_messages_until_reopened(page, held):
    default_store().add("t-1", 1, "user", "echo", "ask", "action", "first")
    assert page.post("close", thread="t-1", yes=True)[0] == 200
    assert page.get("job", thread="t-1")[1]["stopped"]
    assert "reopen" in page.post("send", agent="echo", message="x", thread="t-1")[1]["error"]
    page.post("close", thread="t-1", yes=False)
    assert page.post("send", agent="echo", message="x", thread="t-1")[0] == 200
    assert page.post("close", thread="t-none", yes=True)[0] == 409


def test_a_job_asked_in_a_terminal_can_be_sent_again(page, held):
    store = default_store()
    store.add("t-2", 1, "user", "echo", "ask", "advice", "look at it")
    store.add("t-2", 1, "echo", "user", "error", "advice", '{"error": {"message": "no credit left"}}')
    assert row(page, "t-2")["note"] == "no credit left"
    again = page.post("again", thread="t-2")[1]
    request = store.get_task(again["task"]).request
    assert (request["message"], request["agent"], request["mode"]) == ("look at it", "echo", "advice")


def test_what_agents_asked_each_other_is_not_yours_to_send_again(page):
    default_store().add("t-3", 1, "hermes", "echo", "ask", "advice", "between us")
    assert not page.get("job", thread="t-3")[1]["can_repeat"]
    assert page.post("again", thread="t-3")[0] == 409


def test_search_looks_inside_the_messages(page):
    store = default_store()
    store.add("t-4", 1, "user", "echo", "ask", "action", "about boats")
    store.add("t-5", 1, "user", "echo", "ask", "action", "about trains")
    assert [j["thread"] for j in page.get("state", find="BOATS")[1]["jobs"]] == ["t-4"]


def test_the_stamp_moves_with_the_journal_and_the_agents_file(page, agents_file):
    marks = [page.get("stamp")[1]["stamp"]]
    assert page.get("stamp")[1]["stamp"] == marks[0]
    default_store().add("t-6", 1, "user", "echo", "ask", "action", "x")
    marks.append(page.get("stamp")[1]["stamp"])
    default_store().set_stopped("t-6", True)
    marks.append(page.get("stamp")[1]["stamp"])
    agents_file(agent("other"))
    marks.append(page.get("stamp")[1]["stamp"])
    assert len(set(marks)) == 4


def test_what_was_there_before_the_first_visit_is_not_news(page):
    store = default_store()
    store.add("t-7", 1, "user", "echo", "ask", "action", "x")
    store.add("t-7", 1, "echo", "user", "reply", "action", "y")
    assert not row(page, "t-7")["unread"]
    store.add("t-7", 1, "echo", "user", "reply", "action", "z")
    assert row(page, "t-7")["unread"]
    store.set_meta(jobs.SEEN_KEY, json.dumps([1]))  # damaged: starts over, never breaks the page
    assert not row(page, "t-7")["unread"]


def test_an_unknown_job_and_a_kept_copy(page):
    assert page.get("job", thread="t-nope")[0] == 409
    default_store().add("t-8", 1, "user", "echo", "ask", "action", "keep me")
    assert "keep me" in page.get("export", thread="t-8")[1]["text"]


def test_an_opened_job_gives_the_same_reason_as_its_box(page):
    store = default_store()
    store.add("t-why", 1, "user", "echo", "ask", "action", "go")
    store.add("t-why", 1, "echo", "user", "error", "action", "'echo' returned nothing (exit 3): ")
    told = page.get("job", thread="t-why")[1]
    assert told["note"] == row(page, "t-why")["note"] == "'echo' returned nothing (exit 3)"
