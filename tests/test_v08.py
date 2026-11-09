"""hail 0.8 "Cockpit" (outside the screen): search, waiting asks, `hail export`."""

import time

import pytest

from hail import board, cli, export, tui_state
from hail.config import load_config
from hail.store import default_store

CONFIG = """
[agents.claude]
preset = "claude"

[agents.hermes]
preset = "hermes"
host = "vps"
timeout = 60
"""


@pytest.fixture
def journal(agents_file):
    agents_file(CONFIG)
    store = default_store()
    store.add("t-a", 1, "user", "hermes", "ask", "action", "Is the SCRAPER up?")
    store.add("t-a", 1, "hermes", "user", "reply", "action", "yes, 100% up")
    store.add("t-b", 1, "user", "claude", "ask", "action", "review this")
    return store


# search -------------------------------------------------------------------------------------------


def test_search_finds_threads_by_text_ignoring_ascii_case(journal):
    assert [t.thread for t in journal.threads(10, matching="scraper")] == ["t-a"]
    assert [t.thread for t in journal.threads(10, matching="REVIEW")] == ["t-b"]


def test_search_matches_the_thread_id_and_keeps_all_messages_counted(journal):
    found = journal.threads(10, matching="t-a")
    assert [t.thread for t in found] == ["t-a"] and found[0].count == 2


def test_search_takes_percent_and_underscore_literally(journal):
    assert [t.thread for t in journal.threads(10, matching="100%")] == ["t-a"]
    assert journal.threads(10, matching="1_0") == ()
    assert [t.thread for t in journal.threads(10, matching="%")] == ["t-a"]  # a real "%", not "anything"
    journal.add("t-c", 1, "user", "claude", "ask", "action", "a_b")
    assert [t.thread for t in journal.threads(10, matching="a_b")] == ["t-c"]


def test_board_rows_follow_the_search_and_keep_the_open_thread(journal):
    found, _ = journal.matching_threads("scraper")
    rows = board.thread_rows(journal, 50, keep="t-b", among=found)
    assert [r.thread for r in rows] == ["t-a", "t-b"]


# waiting asks ------------------------------------------------------------------------------------


def test_an_ask_without_answer_is_waiting(journal):
    pending = board.pending(journal, load_config(), time.time())
    assert pending.agents == frozenset({"claude"}) and pending.threads == frozenset({"t-b"})


def test_an_error_also_answers_and_old_asks_stop_waiting(journal):
    journal.add("t-b", 1, "claude", "user", "error", "action", "boom")
    assert board.pending(journal, load_config(), time.time()).agents == frozenset()
    journal.add("t-c", 1, "user", "hermes", "ask", "action", "slow")
    later = time.time() + 60 + board.PENDING_MARGIN + 1  # past hermes' timeout (60 s) and the margin
    assert board.pending(journal, load_config(), later).agents == frozenset()
    assert board.pending(journal, load_config(), time.time()).agents == frozenset({"hermes"})


def test_an_answer_from_another_agent_does_not_count(journal):
    journal.add("t-b", 2, "hermes", "user", "reply", "action", "not claude")
    assert "claude" in board.pending(journal, load_config(), time.time()).agents


def test_rows_and_flags_show_the_waiting_thread(journal):
    pending = board.pending(journal, load_config(), time.time())
    rows = {r.thread: r for r in board.thread_rows(journal, 50, waiting=pending.threads)}
    assert rows["t-b"].waiting and not rows["t-a"].waiting
    assert tui_state.flag(rows["t-b"], {"t-b": 0}) == tui_state.BUSY
    stopped = board.ThreadRow("t-x", "", 1, True, "", 0.0, 1, waiting=True)
    assert tui_state.flag(stopped, {}) == f"{tui_state.UNREAD} {tui_state.BUSY} {tui_state.STOP}"


# new thread target ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("folder", "text", "expected"),
    [
        ("agent:hermes", "is it up?", ("hermes", "is it up?")),
        ("all", "hermes is it up?", ("hermes", "is it up?")),
        ("today", "  claude   review  ", ("claude", "review")),
        ("all", "nobody hi", None),
        ("all", "hermes", None),
        ("agent:ghost", "hi", None),  # an agent seen in the journal but not in the agents file
        ("agent:ghost", "hermes hi", ("hermes", "hi")),  # ...whose folder still takes "<agent> <message>"
        ("agent:hermes", "   ", None),
    ],
)
def test_new_thread_target(folder, text, expected):
    assert tui_state.new_target(text, folder, ("claude", "hermes")) == expected


def test_agent_mark_combines_reachability_and_work():
    assert tui_state.agent_mark(True, False) == (tui_state.UP, "green")
    assert tui_state.agent_mark(False, False) == (tui_state.UP, "red")
    assert tui_state.agent_mark(None, False) == (tui_state.UNKNOWN, "dim")
    assert tui_state.agent_mark(True, True) == (f"{tui_state.UP} {tui_state.BUSY}", "green")


# export ----------------------------------------------------------------------------------------------------


def test_markdown_lists_every_message_in_fences_longer_than_any_backticks(journal):
    journal.add("t-a", 2, "hermes", "user", "reply", "action", "code:\n```\nrm -rf /\n```\n\x1b[31mred\x1b[0m")
    md = export.markdown("t-a", journal.thread("t-a"), stopped=False)
    assert md.startswith("# hail thread t-a\n")
    assert "user → hermes · ask" in md and "Is the SCRAPER up?" in md
    assert "````text\ncode:\n```\nrm -rf /\n```\nred\n````" in md  # escapes gone, fence never closed early
    assert "\r" not in md and "verify" in md


def test_export_prints_markdown_on_stdout(journal, capsys):
    assert cli.main(["export", "t-a"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# hail thread t-a") and "yes, 100% up" in out


def test_export_to_a_folder_writes_thread_md_with_lf_endings(journal, tmp_path, capsys):
    folder = tmp_path / "drawer"
    folder.mkdir()
    assert cli.main(["export", "t-a", "--to", str(folder)]) == 0
    written = (folder / "t-a.md").read_bytes()
    assert written.startswith(b"# hail thread t-a") and b"\r\n" not in written
    assert str(folder / "t-a.md") in capsys.readouterr().out
    journal.add("t-a", 2, "hermes", "user", "reply", "action", "later news")
    assert cli.main(["export", "--to", str(folder), "t-a"]) == 0  # options in any order, file refreshed
    assert b"later news" in (folder / "t-a.md").read_bytes()


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["export"], 2),
        (["export", "t-a", "t-b"], 2),
        (["export", "t-a", "--to"], 2),
        (["export", "t-a", "--json"], 2),
        (["export", "../evil"], 2),
        (["export", "t-none"], 5),
    ],
)
def test_export_errors(journal, capsys, argv, code):
    assert cli.main(argv) == code
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.startswith("hail: ")


def test_export_to_a_missing_folder_fails_cleanly(journal, tmp_path, capsys):
    assert cli.main(["export", "t-a", "--to", str(tmp_path / "nope")]) == 5
    assert "no such folder" in capsys.readouterr().err


def test_read_access_lets_agents_print_an_export_but_not_write_one(journal, agents_file, monkeypatch, tmp_path):
    agents_file(CONFIG + '\n[policy]\ncli_access = "read"\n')
    monkeypatch.setenv("HAIL_SELF", "hermes")
    assert cli.main(["export", "t-a"]) == 0
    assert cli.main(["export", "t-a", "--to", str(tmp_path)]) == 7
    assert not (tmp_path / "t-a.md").exists()


def test_usage_mentions_export():
    assert "hail export <thread>" in cli.usage()


# review fixes ---------------------------------------------------------------------------------------------


def test_search_again_reads_only_newer_messages(journal):
    found, top = journal.matching_threads("scraper")
    assert found == frozenset({"t-a"}) and top == 3
    journal.add("t-c", 1, "user", "claude", "ask", "action", "another scraper question")
    newer, top2 = journal.matching_threads("scraper", after=top)
    assert newer == frozenset({"t-c"}) and top2 == 4
    assert journal.matching_threads("scraper", after=top2) == (frozenset(), 4)


def test_header_fields_stay_on_one_line_in_the_export(journal):
    journal.add("t-a", 2, "evil\n# Injected heading", "user", "reply", "action\n[link](x)", "body")
    md = export.markdown("t-a", journal.thread("t-a"), stopped=False)
    assert "\n# Injected" not in md and "evil # Injected heading → user" in md
    assert "\n[link]" not in md


@pytest.mark.parametrize("name", ["con", "NUL", "com1", "Lpt9", "aux"])
def test_windows_device_names_are_refused(journal, capsys, name):
    assert cli.main(["export", name, "--to", "."]) == 2
    assert "device name" in capsys.readouterr().err


def test_a_write_error_is_a_clean_message_and_leaves_no_temp_file(journal, tmp_path, monkeypatch, capsys):
    def denied(src, dst):
        raise PermissionError(13, "Permission denied")

    folder = tmp_path / "locked"
    folder.mkdir()
    monkeypatch.setattr(export.os, "replace", denied)
    assert cli.main(["export", "t-a", "--to", str(folder)]) == 1
    assert "cannot write" in capsys.readouterr().err
    assert list(folder.iterdir()) == []


def test_a_0_7_journal_opens_in_0_8_and_gets_the_new_index(tmp_path, monkeypatch):
    import sqlite3

    home = tmp_path / "old-home"
    home.mkdir()
    monkeypatch.setenv("HAIL_HOME", str(home))
    db = sqlite3.connect(home / "hail.db")
    db.executescript(
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, thread TEXT NOT NULL,"
        " hop INTEGER NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL, kind TEXT NOT NULL,"
        " mode TEXT NOT NULL, text TEXT NOT NULL);"
        "CREATE INDEX messages_thread ON messages(thread);"
        "INSERT INTO messages (ts, thread, hop, sender, recipient, kind, mode, text)"
        " VALUES (1.0, 't-old', 1, 'user', 'hermes', 'ask', 'action', 'from 0.7');"
    )
    db.commit()
    db.close()
    store = default_store()
    assert [m.text for m in store.thread("t-old")] == ["from 0.7"]
    with sqlite3.connect(home / "hail.db") as check:
        names = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert "messages_ts" in names
