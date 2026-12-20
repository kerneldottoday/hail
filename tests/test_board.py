"""board.py: what `hail tui` shows, read from the journal and the agents file (no Textual needed)."""

import time

import pytest

from hail import board
from hail.config import load_config
from hail.store import Event, default_store

CONFIG = """
[agents.claude]
preset = "claude"
skills = ["code-review"]

[agents.hermes]
preset = "hermes"
host = "vps"
max_calls_per_day = 40
"""


def test_thread_rows_newest_first_with_stop_mark(tmp_path):
    store = default_store()
    store.add("t-old", 0, "user", "claude", "ask", "action", "first")
    store.add("t-new", 1, "hermes", "claude", "ask", "advice", "second")
    store.set_stopped("t-old", True)
    rows = board.thread_rows(store, 10)
    assert [r.thread for r in rows] == ["t-new", "t-old"]
    assert rows[1].stopped and not rows[0].stopped
    assert rows[0].agents == ("claude", "hermes") and rows[1].agents == ("claude",)


def test_message_lines_are_cleaned_and_marked(tmp_path):
    store = default_store()
    store.add("t-1", 1, "user", "hermes", "ask", "action", "status?")
    store.add("t-1", 1, "hermes", "user", "reply", "action", "ok\x1b]0;pwned\x07 [red]all good[/red]")
    lines = board.message_lines(store, "t-1")
    assert (lines[0].who, lines[1].who) == ("you → hermes", "hermes") and lines[0].kind == "ask"
    assert "\x1b" not in lines[1].text and "[red]" in lines[1].text  # kept as text, never as markup
    assert lines[1].untrusted and not lines[0].untrusted


def test_a_reply_goes_to_the_agent_you_asked_last(tmp_path):
    store = default_store()
    store.add("t-1", 1, "user", "hermes", "ask", "action", "a")
    store.add("t-1", 1, "hermes", "user", "reply", "action", "b")
    store.add("t-1", 2, "hermes", "claude", "ask", "advice", "c")
    assert board.reply_target(store.thread("t-1")) == "hermes"  # claude was asked by hermes, not by you
    store.add("t-1", 1, "user", "claude", "ask", "action", "d")
    assert board.reply_target(store.thread("t-1")) == "claude"
    store.add("t-2", 1, "hermes", "claude", "ask", "advice", "a thread without you")
    assert board.reply_target(store.thread("t-2")) == "claude"
    assert board.reply_target(()) is None


def test_agent_rows_show_daily_budget(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-1", 1, "user", "hermes", "ask", "action", "a")
    store.add("t-1", 1, "user", "hermes", "ask", "action", "b")
    rows = {r.name: r for r in board.agent_rows(load_config(), store)}
    assert rows["hermes"].calls_today == 2 and rows["hermes"].daily_cap == 40
    assert rows["hermes"].where == "vps" and rows["claude"].where == "local"
    assert rows["claude"].daily_cap is None and rows["claude"].skills == "code-review"
    assert rows["hermes"].advice_enforced and rows["claude"].advice_enforced


# where a thread stands --------------------------------------------------------------------------------


def state(*events, waiting=False):
    """Events as (seconds, kind, sender, recipient)."""
    rows = tuple(Event(i, kind, sender, to, 1000.0 + at) for i, (at, kind, sender, to) in enumerate(events))
    where, asked = board.thread_state(rows, waiting)
    return where, not asked


ASK = (0, "ask", "user", "hermes")


def test_a_thread_stands_where_its_last_question_stands():
    assert state() == (board.IDLE, True)
    assert state(ASK, waiting=True) == (board.RUNNING, False)
    assert state(ASK) == (board.UNSURE, False)  # nobody works on it any more
    assert state(ASK, (9, "reply", "hermes", "user")) == (board.DONE, True)
    assert state(ASK, (9, "uncertain", "hermes", "user")) == (board.UNSURE, True)
    assert state((0, "refused", "user", "hermes")) == (board.FAILED, True)


def test_a_missing_file_turns_the_reply_into_a_failure_and_a_new_question_starts_over():
    failed = (ASK, (9, "reply", "hermes", "user"), (9, "error", "hermes", "user"))
    assert state(*failed) == (board.FAILED, True)
    assert state(*failed, (60, "ask", "user", "claude"), (70, "reply", "claude", "user")) == (board.DONE, True)


def test_an_agent_consulting_another_does_not_decide_for_the_thread():
    nested = (ASK, (9, "ask", "hermes", "claude"), (12, "error", "claude", "hermes"))
    assert state(*nested, waiting=True) == (board.RUNNING, False)
    assert state(*nested, (20, "reply", "hermes", "user")) == (board.DONE, True)


def test_a_council_runs_until_the_last_answer_and_shows_the_worst():
    asks = (ASK, (0.1, "ask", "user", "claude"))
    one = (*asks, (5, "error", "claude", "user"))
    assert state(*one, waiting=True) == (board.RUNNING, False)
    assert state(*one, (9, "reply", "hermes", "user")) == (board.FAILED, True)


def test_rows_carry_the_question_the_agents_and_who_wrote_last(tmp_path):
    store = default_store()
    store.add("t", 1, "user", "hermes", "ask", "action", "first\nquestion \x1b[31mred")
    store.add("t", 1, "hermes", "user", "reply", "action", "a")
    store.add("t", 1, "user", "hermes", "ask", "action", "second")
    (only,) = board.thread_rows(store, 10, waiting={"t"})
    assert (only.title, only.agents, only.state) == ("first question red", ("hermes",), board.RUNNING)
    assert only.from_others == 1 and only.others_ts <= only.last_ts


# background tasks ----------------------------------------------------------------------------------------


def _task(store, thread, status="submitted", error=""):
    store.create_task(f"k-{thread}", {"thread": thread, "agent": "hermes", "message": "hello there"})
    if status != "submitted":
        store.update_task(f"k-{thread}", status, error=error)
    return board.recent_tasks(store, time.time())


def test_a_message_just_sent_shows_before_the_worker_writes_it(tmp_path):
    store = default_store()
    (sent,) = board.thread_rows(store, 10, tasks=_task(store, "t-new"))
    assert (sent.thread, sent.title, sent.agents, sent.state) == ("t-new", "hello there", ("hermes",), board.RUNNING)
    store.add("t-new", 1, "user", "hermes", "ask", "action", "hello there")
    assert len(board.thread_rows(store, 10, tasks=board.recent_tasks(store, time.time()))) == 1


def test_a_message_that_never_left_shows_as_failed_with_its_reason(tmp_path):
    store = default_store()
    (lost,) = board.thread_rows(store, 10, tasks=_task(store, "t", "failed", "could not start the worker"))
    assert lost.state == board.FAILED and lost.note == "could not start the worker"
    assert board.thread_rows(store, 10, among=frozenset(), tasks=board.recent_tasks(store, time.time())) == ()


def test_a_dead_worker_ends_the_wait_at_once(agents_file):
    """It used to look busy until the agent's time limit."""
    agents_file(CONFIG)
    store, config = default_store(), load_config()
    store.add("t", 1, "user", "hermes", "ask", "action", "hey")
    tasks = _task(store, "t", "working")
    assert board.pending(store, config, time.time(), tasks).threads == {"t"}
    tasks = _task_ended(store)
    pending = board.pending(store, config, time.time(), tasks)
    assert not pending.threads and not pending.agents
    (row,) = board.thread_rows(store, 10, waiting=pending.threads, tasks=tasks)
    assert row.state == board.UNSURE and row.note == "the worker died"


@pytest.mark.parametrize(
    ("status", "state"),
    [("submitted", board.RUNNING), ("failed", board.FAILED), ("uncertain", board.UNSURE), ("completed", board.DONE)],
)
def test_a_follow_up_that_is_not_in_the_journal_is_not_hidden_by_the_last_answer(tmp_path, status, state):
    store = default_store()
    store.add("t", 1, "user", "hermes", "ask", "action", "a")
    store.add("t", 1, "hermes", "user", "reply", "action", "b")
    time.sleep(0.02)
    (row,) = board.thread_rows(store, 10, tasks=_task(store, "t", status, "nothing was sent"))
    assert row.state == state and row.note == ("" if status in ("submitted", "completed") else "nothing was sent")


def test_the_error_of_an_older_task_is_not_given_to_a_later_question(tmp_path):
    store = default_store()
    store.add("t", 1, "user", "hermes", "ask", "action", "a")
    tasks = _task(store, "t", "uncertain", "old trouble")
    time.sleep(0.02)
    store.add("t", 1, "user", "hermes", "ask", "action", "b")
    (row,) = board.thread_rows(store, 10, tasks=tasks)
    assert (row.state, row.note) == (board.UNSURE, board.NO_ANSWER)


def test_an_old_failed_message_does_not_stay_on_top(tmp_path):
    store = default_store()
    tasks = _task(store, "t-old", "failed", "x")
    time.sleep(0.02)
    store.add("t-new", 1, "user", "hermes", "ask", "action", "a")
    assert [r.thread for r in board.thread_rows(store, 10, tasks=tasks)] == ["t-new", "t-old"]


def test_text_cannot_be_shown_in_another_order(tmp_path):
    store = default_store()
    store.add("t", 1, "user", "hermes", "ask", "action", "a\u202etxt.exe")
    assert board.thread_rows(store, 10)[0].title == "atxt.exe" == board.message_lines(store, "t")[0].text


def _task_ended(store):
    store.end_lost("k-t", "the worker died")
    return board.recent_tasks(store, time.time())


# views -----------------------------------------------------------------------------------------------------


def test_views():
    now = 1_800_000_000.0

    def row(state=board.DONE, agents=("hermes",), ago=0.0, stopped=False):
        return board.ThreadRow("t", "", agents, state, now - ago, stopped)

    assert board.in_view(row(), board.ALL, now) and board.in_view(row(), "agent:hermes", now)
    assert not board.in_view(row(), "agent:claude", now) and not board.in_view(row(agents=()), "agent:", now)
    assert board.in_view(row(board.RUNNING), board.RUNNING, now) and not board.in_view(row(), board.RUNNING, now)
    assert all(board.in_view(row(s), board.CHECK, now) for s in (board.FAILED, board.UNSURE))
    assert not board.in_view(row(board.FAILED, ago=8 * 86400), board.CHECK, now)  # old news
    assert board.in_view(row(stopped=True), board.STOPPED, now) and not board.in_view(row(), board.STOPPED, now)


def test_a_new_message_goes_to_the_agent_asked_last(agents_file):
    agents_file(CONFIG)
    store, config = default_store(), load_config()
    assert board.first_choice(store, config) == "claude"  # nobody asked yet: the first of the file
    store.add("t", 1, "user", "hermes", "ask", "action", "a")
    store.add("t", 1, "user", "gone", "ask", "action", "an agent removed since")
    store.add("t", 2, "hermes", "claude", "ask", "advice", "not asked by you")
    assert board.first_choice(store, config) == "hermes"
