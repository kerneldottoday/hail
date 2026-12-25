"""The hail journal: every message, thread and background task, in one SQLite file.

SQLite ships with Python and handles several hail processes writing at once
(an agent consulting another while a background task finishes). One short
connection per operation keeps it safe across threads.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from .errors import LaterReason
from .redact import redact
from .taskstore import ACTIVE, TaskStore
from .taskstore import Task as Task  # re-exported: callers import it from here

USER_SENDER = "user"  # same value as envelope.USER (no import: envelope sits above the store)

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, thread TEXT NOT NULL, hop INTEGER NOT NULL,
  sender TEXT NOT NULL, recipient TEXT NOT NULL, kind TEXT NOT NULL, mode TEXT NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread);
CREATE INDEX IF NOT EXISTS messages_ts ON messages(ts);
CREATE TABLE IF NOT EXISTS threads (
  thread TEXT PRIMARY KEY, created REAL NOT NULL, title TEXT NOT NULL DEFAULT '',
  stopped INTEGER NOT NULL DEFAULT 0, topic_id INTEGER
);
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, created REAL NOT NULL, updated REAL NOT NULL, status TEXT NOT NULL,
  request TEXT NOT NULL, result TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS task_refs (
  ref TEXT PRIMARY KEY, task TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_watch (
  task TEXT PRIMARY KEY, session TEXT NOT NULL, folder TEXT NOT NULL DEFAULT '',
  seen INTEGER NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0, notices INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inbox_seen (
  agent TEXT NOT NULL, item TEXT NOT NULL, ts REAL NOT NULL, PRIMARY KEY (agent, item)
);
"""
MESSAGE_COLUMNS = "id, ts, thread, hop, sender, recipient, kind, mode, text"
DAY = 86400
MAX_MATCHES = 900  # threads kept by a search: under SQLite's oldest limit of 999 bound values


@dataclass(frozen=True)
class Message:
    id: int
    ts: float
    thread: str
    hop: int
    sender: str
    recipient: str
    kind: str  # ask | reply | error | uncertain | refused | human
    mode: str
    text: str


class Event(NamedTuple):
    """A message without its text."""

    id: int
    kind: str
    sender: str
    recipient: str
    ts: float


@dataclass(frozen=True)
class ThreadSummary:
    thread: str
    started: float
    last: float
    count: int
    stopped: bool
    from_others: int = 0  # messages not written by the user (what can be unread)


def _budget_reason(db: sqlite3.Connection, thread: str, now: float, max_calls: int, rate: int) -> str | None:
    stopped = db.execute("SELECT stopped FROM threads WHERE thread = ?", (thread,)).fetchone()
    if stopped and stopped[0]:
        return f"thread {thread} was stopped by the human (hail resume {thread} to reopen it)"
    asked = db.execute("SELECT COUNT(*) FROM messages WHERE thread = ? AND kind = 'ask'", (thread,)).fetchone()[0]
    if asked >= max_calls:
        return f"thread budget used ({max_calls} calls)"
    recent = db.execute("SELECT COUNT(*) FROM messages WHERE kind = 'ask' AND ts >= ?", (now - 60,)).fetchone()[0]
    if recent >= rate:
        return LaterReason(f"circuit breaker: more than {rate} calls in the last minute")
    return None


def _daily_reason(db: sqlite3.Connection, recipient: str, now: float, daily: int | None) -> str | None:
    """Per-agent cap over a rolling 24 h, all callers and threads together (paid agents)."""
    if daily is None:
        return None
    asked = db.execute(
        "SELECT COUNT(*) FROM messages WHERE recipient = ? AND kind = 'ask' AND ts >= ?", (recipient, now - 86400)
    ).fetchone()[0]
    if asked >= daily:
        return LaterReason(f"'{recipient}' reached its daily limit ({daily} calls in 24 h, max_calls_per_day)")
    return None


def _escape_like(text: str) -> str:
    """Make %, _ and the escape character itself literal in a LIKE pattern (ESCAPE '\\')."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def hail_home() -> Path:
    env = os.environ.get("HAIL_HOME")
    return Path(env).expanduser() if env else Path.home() / ".hail"


def _make_private(path: Path) -> None:
    """The journal holds every exchange between agents: owner-only, also when it already exists."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))  # SQLite gives its -wal/-shm files the same mode
    if os.name == "posix":
        os.chmod(path.parent, 0o700)
        os.chmod(path, 0o600)


def default_store() -> Store:
    return Store(hail_home() / "hail.db")


class Store(TaskStore):
    def __init__(self, path: Path) -> None:
        self.path = path
        _make_private(path)
        with self._db() as db:
            try:
                db.execute("PRAGMA journal_mode=WAL")  # readers never wait for the writer; persistent once set
            except sqlite3.OperationalError:
                pass  # another process holds the lock right now: it is setting WAL too, or already did
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        try:
            with db:
                yield db
        finally:
            db.close()

    # messages ---------------------------------------------------------------

    def add(self, thread: str, hop: int, sender: str, recipient: str, kind: str, mode: str, text: str) -> int:
        self.ensure_thread(thread, "")
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO messages (ts, thread, hop, sender, recipient, kind, mode, text) VALUES (?,?,?,?,?,?,?,?)",
                (time.time(), thread, hop, sender, recipient, kind, mode, redact(text)),
            )
            return int(cur.lastrowid or 0)

    def try_ask(
        self,
        thread: str,
        hop: int,
        sender: str,
        recipient: str,
        mode: str,
        text: str,
        max_calls: int,
        rate: int,
        daily: int | None = None,
    ) -> str | None:
        """Check the thread and machine budgets and record the ask in one transaction.

        Returns why the ask was refused (the refusal is recorded instead), or None.
        """
        self.ensure_thread(thread, "")
        now = time.time()
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            reason = _budget_reason(db, thread, now, max_calls, rate) or _daily_reason(db, recipient, now, daily)
            kind, body = ("refused", reason) if reason else ("ask", redact(text))
            db.execute(
                "INSERT INTO messages (ts, thread, hop, sender, recipient, kind, mode, text) VALUES (?,?,?,?,?,?,?,?)",
                (now, thread, hop, sender, recipient, kind, mode, body),
            )
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()
        return reason

    def thread(self, thread: str, after: int = 0) -> tuple[Message, ...]:
        return self._messages("WHERE thread = ? AND id > ? ORDER BY id", (thread, after))

    def outline(self, threads: Collection[str]) -> dict[str, tuple[Event, ...]]:
        """Who did what and when in each thread, oldest first, without the texts."""
        found: dict[str, list[Event]] = {t: [] for t in threads}
        marks = ",".join("?" * len(found))
        with self._db() as db:
            rows = db.execute(
                f"SELECT thread, id, kind, sender, recipient, ts FROM messages WHERE thread IN ({marks}) ORDER BY id",
                tuple(found),
            ).fetchall()
        for thread, *event in rows:
            found[thread].append(Event(*event))
        return {thread: tuple(events) for thread, events in found.items()}

    def opening_words(self, message_ids: Collection[int], size: int = 200) -> dict[int, str]:
        """The start of each of these messages."""
        marks = ",".join("?" * len(message_ids))
        with self._db() as db:
            rows = db.execute(
                f"SELECT id, SUBSTR(text, 1, ?) FROM messages WHERE id IN ({marks})", (size, *message_ids)
            ).fetchall()
        return {int(r[0]): str(r[1]) for r in rows}

    def asked_by(self, sender: str, limit: int = 20) -> tuple[str, ...]:
        """Who this sender asked last, most recent first."""
        with self._db() as db:
            rows = db.execute(
                "SELECT recipient FROM messages WHERE kind = 'ask' AND sender = ? ORDER BY id DESC LIMIT ?",
                (sender, limit),
            ).fetchall()
        return tuple(str(r[0]) for r in rows)

    def recent(self, limit: int, grep: str | None = None) -> tuple[Message, ...]:
        where, args = ("WHERE text LIKE ?", (f"%{grep}%",)) if grep else ("", ())
        rows = self._messages(f"{where} ORDER BY id DESC LIMIT ?", (*args, limit))
        return tuple(reversed(rows))

    def history(self, thread: str, agent: str) -> tuple[tuple[str, str], ...]:
        """Past asks to ``agent`` and its replies in ``thread``, oldest first."""
        rows = self._messages(
            "WHERE thread = ? AND ((recipient = ? AND kind = 'ask') OR (sender = ? AND kind = 'reply')) ORDER BY id",
            (thread, agent, agent),
        )
        return tuple((m.sender, m.text) for m in rows)

    def last_outcome(self, agent: str) -> Message | None:
        """How the last ask to ``agent`` that ended did end (None = none did).

        A missing --expect file is journaled as an error right after the reply: the reply is returned, it did answer.
        """
        ended = self._messages(
            "WHERE sender = ? AND kind IN ('reply', 'error', 'uncertain') ORDER BY id DESC LIMIT 1", (agent,)
        )
        if not ended or ended[0].kind == "reply":
            return ended[0] if ended else None
        before = self._messages(
            "WHERE thread = ? AND id < ? AND (sender = ? OR recipient = ?) ORDER BY id DESC LIMIT 1",
            (ended[0].thread, ended[0].id, agent, agent),
        )
        return before[0] if before and before[0].kind == "reply" and before[0].sender == agent else ended[0]

    def notes(self, thread: str) -> tuple[str, ...]:
        return tuple(m.text for m in self._messages("WHERE thread = ? AND kind = 'human' ORDER BY id", (thread,)))

    def depth_of(self, thread: str, agent: str) -> int:
        """Hop at which ``agent`` was last asked something in ``thread`` (0 = never)."""
        row = self._one(
            "SELECT hop FROM messages WHERE thread = ? AND recipient = ? AND kind = 'ask' ORDER BY id DESC LIMIT 1",
            (thread, agent),
        )
        return int(row[0]) if row else 0

    def count_asks(self, thread: str) -> int:
        row = self._one("SELECT COUNT(*) FROM messages WHERE thread = ? AND kind = 'ask'", (thread,))
        return int(row[0]) if row else 0

    def asks_to(self, recipient: str, since: float) -> int:
        """Asks sent to ``recipient`` since ``since`` (the window max_calls_per_day counts)."""
        row = self._one(
            "SELECT COUNT(*) FROM messages WHERE recipient = ? AND kind = 'ask' AND ts >= ?", (recipient, since)
        )
        return int(row[0]) if row else 0

    def asks_since(self, since: float) -> int:
        row = self._one("SELECT COUNT(*) FROM messages WHERE kind = 'ask' AND ts >= ?", (since,))
        return int(row[0]) if row else 0

    def threads(
        self,
        limit: int,
        only: str | None = None,
        matching: str | None = None,
        among: Collection[str] | None = None,
    ) -> tuple[ThreadSummary, ...]:
        """Threads, most recently active first; ``only`` = that single thread.

        ``among``: only these threads. ``matching``: only threads whose id or one of whose messages contains
        this text (ASCII case ignored; see ``matching_threads``).
        """
        if matching is not None:
            among = self.matching_threads(matching)[0]
        where = ""
        args: tuple[str, ...] = ()
        if only:
            where, args = "WHERE m.thread = ? ", (only,)
        elif among is not None:
            if not among:
                return ()
            picked = tuple(among)[:MAX_MATCHES]
            where, args = f"WHERE m.thread IN ({','.join('?' * len(picked))}) ", picked
        with self._db() as db:
            rows = db.execute(
                "SELECT m.thread, MIN(m.ts), MAX(m.ts), COUNT(*), COALESCE(t.stopped, 0), "
                "SUM(m.sender != ?) FROM messages m "
                f"LEFT JOIN threads t ON t.thread = m.thread {where}GROUP BY m.thread ORDER BY MAX(m.id) DESC LIMIT ?",
                (USER_SENDER, *args, limit),
            ).fetchall()
        return tuple(ThreadSummary(r[0], r[1], r[2], r[3], bool(r[4]), int(r[5] or 0)) for r in rows)

    def matching_threads(self, text: str, after: int = 0) -> tuple[frozenset[str], int]:
        """Threads with a message newer than id ``after`` whose text (or thread id) contains ``text``.

        Returns them (at most MAX_MATCHES, the most recent matches first) and the last message id looked at,
        so a caller can search again later from there instead of reading the whole journal each time.
        """
        like = "%" + _escape_like(text) + "%"
        with self._db() as db:
            top = int(db.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0])
            rows = db.execute(
                "SELECT thread FROM messages WHERE id > ? AND id <= ? "
                "AND (text LIKE ? ESCAPE '\\' OR thread LIKE ? ESCAPE '\\') "
                "GROUP BY thread ORDER BY MAX(id) DESC LIMIT ?",
                (after, top, like, like, MAX_MATCHES),
            ).fetchall()
        return frozenset(str(r[0]) for r in rows), top

    def unanswered(self, since: float) -> tuple[tuple[str, str, float], ...]:
        """(thread, agent, time) of asks since ``since`` that the agent has not answered yet."""
        with self._db() as db:
            rows = db.execute(
                "SELECT a.thread, a.recipient, a.ts FROM messages a WHERE a.kind = 'ask' AND a.ts >= ? "
                "AND NOT EXISTS (SELECT 1 FROM messages r WHERE r.thread = a.thread AND r.id > a.id "
                "AND r.sender = a.recipient AND r.kind IN ('reply', 'error', 'uncertain'))",
                (since,),
            ).fetchall()
        return tuple((str(r[0]), str(r[1]), float(r[2])) for r in rows)

    def marks(self) -> tuple[int, str, int]:
        """Three cheap marks that move when a message is written, a task moves or a thread is stopped."""
        with self._db() as db:
            top = db.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]
            count, last = db.execute("SELECT COUNT(*), COALESCE(MAX(updated), 0) FROM tasks").fetchone()
            stopped = db.execute("SELECT COUNT(*) FROM threads WHERE stopped = 1").fetchone()[0]
        return int(top), f"{count}.{last}", int(stopped)

    # threads ----------------------------------------------------------------

    def ensure_thread(self, thread: str, title: str) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO threads (thread, created, title) VALUES (?,?,?)", (thread, time.time(), title)
            )

    def set_stopped(self, thread: str, stopped: bool) -> None:
        self.ensure_thread(thread, "")
        with self._db() as db:
            db.execute("UPDATE threads SET stopped = ? WHERE thread = ?", (int(stopped), thread))

    def is_stopped(self, thread: str) -> bool:
        row = self._one("SELECT stopped FROM threads WHERE thread = ?", (thread,))
        return bool(row and row[0])

    def set_topic(self, thread: str, topic_id: int) -> None:
        self.ensure_thread(thread, "")
        with self._db() as db:
            db.execute("UPDATE threads SET topic_id = ? WHERE thread = ?", (topic_id, thread))

    def topic_of(self, thread: str) -> int | None:
        row = self._one("SELECT topic_id FROM threads WHERE thread = ?", (thread,))
        return int(row[0]) if row and row[0] is not None else None

    def thread_of_topic(self, topic_id: int) -> str | None:
        row = self._one("SELECT thread FROM threads WHERE topic_id = ?", (topic_id,))
        return str(row[0]) if row else None

    # retention ----------------------------------------------------------------

    def prune(self, older_than_days: int) -> int:
        """Delete messages, empty threads and finished tasks older than N days; returns messages removed."""
        if not isinstance(older_than_days, int) or isinstance(older_than_days, bool) or older_than_days <= 0:
            raise ValueError("days must be a positive integer")
        cutoff = time.time() - older_than_days * DAY
        with self._db() as db:
            removed = db.execute("DELETE FROM messages WHERE ts < ?", (cutoff,)).rowcount
            db.execute(
                "DELETE FROM threads WHERE created < ? AND thread NOT IN (SELECT DISTINCT thread FROM messages)",
                (cutoff,),
            )
            db.execute(f"DELETE FROM tasks WHERE updated < ? AND status NOT IN {ACTIVE}", (cutoff,))
            db.execute("DELETE FROM task_refs WHERE task NOT IN (SELECT id FROM tasks)")
            db.execute("DELETE FROM task_watch WHERE task NOT IN (SELECT id FROM tasks)")
        self.forget_dead_locks()
        return removed

    def auto_prune(self, retention_days: int | None) -> int:
        """Apply ``[journal] retention_days`` at most once a day."""
        if not retention_days:
            return 0
        last = float(self.get_meta("last_prune") or 0)
        now = time.time()
        if now - last < DAY:
            return 0
        removed = self.prune(retention_days)
        self.set_meta("last_prune", str(now))  # only once it worked, so a failure is retried
        return removed

    # meta -------------------------------------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))

    def get_meta(self, key: str) -> str | None:
        row = self._one("SELECT value FROM meta WHERE key = ?", (key,))
        return str(row[0]) if row else None

    # inbox ------------------------------------------------------------------

    def mark_seen(self, agent: str, items: list[str]) -> None:
        now = time.time()
        with self._db() as db:
            db.executemany(
                "INSERT OR IGNORE INTO inbox_seen (agent, item, ts) VALUES (?,?,?)", [(agent, i, now) for i in items]
            )

    def seen_items(self, agent: str) -> set[str]:
        with self._db() as db:
            rows = db.execute("SELECT item FROM inbox_seen WHERE agent = ?", (agent,)).fetchall()
        return {str(r[0]) for r in rows}

    # helpers ----------------------------------------------------------------

    def _messages(self, tail: str, args: tuple[Any, ...]) -> tuple[Message, ...]:
        with self._db() as db:
            rows = db.execute(f"SELECT {MESSAGE_COLUMNS} FROM messages {tail}", args).fetchall()
        return tuple(Message(*r) for r in rows)

    def _one(self, sql: str, args: tuple[Any, ...]) -> tuple[Any, ...] | None:
        with self._db() as db:
            return db.execute(sql, args).fetchone()
