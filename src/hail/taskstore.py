"""Background tasks in the journal: create (with an optional idempotency ref), claim, update, reap."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import liveness
from .errors import UsageError
from .redact import redact

ACTIVE = "('submitted', 'working')"
MAX_NOTICES = 3  # times a session is told about one ended task it does not open


@dataclass(frozen=True)
class Task:
    id: str
    status: str  # submitted | working | completed | failed | uncertain (no answer came back)
    request: dict[str, Any]
    result: str
    error: str
    created: float
    updated: float
    ref: str | None = None  # the --ref that names it, if any


def _ref_hit(db: sqlite3.Connection, ref: str, digest: str) -> str | None:
    """The live task already named ``ref`` (a failed one may be retried), or None."""
    row = db.execute(
        "SELECT r.task, r.digest, t.status FROM task_refs r LEFT JOIN tasks t ON t.id = r.task WHERE r.ref = ?",
        (ref,),
    ).fetchone()
    if row is None or row[2] is None:
        return None
    if row[1] != digest:
        raise UsageError(f"ref '{ref}' already names another request: use a new ref")
    return None if row[2] == "failed" else str(row[0])


class TaskStore:
    """Task methods of ``Store``, which provides the database helpers below."""

    path: Path

    def _db(self) -> AbstractContextManager[sqlite3.Connection]:
        raise NotImplementedError

    def _one(self, sql: str, args: tuple[Any, ...]) -> tuple[Any, ...] | None:
        raise NotImplementedError

    def count_active_tasks(self) -> int:
        row = self._one(f"SELECT COUNT(*) FROM tasks WHERE status IN {ACTIVE}", ())
        return int(row[0]) if row else 0

    def active_threads(self) -> frozenset[str]:
        """Threads with a background task that has not ended."""
        with self._db() as db:
            rows = db.execute(f"SELECT request FROM tasks WHERE status IN {ACTIVE}").fetchall()
        return frozenset(str(json.loads(r[0]).get("thread")) for r in rows)

    def reap_stale(self, max_age: float, keep: tuple[str, ...] = ()) -> int:
        """End tasks not updated for ``max_age`` seconds, except ``keep``: their worker died (reboot, kill).

        One that was working may have reached the agent: uncertain, so its ref does not run it again.
        """
        now = time.time()
        marks = ",".join("?" * len(keep))
        with self._db() as db:
            cur = db.execute(
                f"UPDATE tasks SET status = CASE status WHEN 'working' THEN 'uncertain' ELSE 'failed' END, "
                f"error = ?, updated = ? WHERE status IN {ACTIVE} AND updated < ? AND id NOT IN ({marks})",
                ("stale: the background worker stopped without reporting", now, now - max_age, *keep),
            )
            return cur.rowcount

    def working_tasks(self) -> tuple[str, ...]:
        with self._db() as db:
            return tuple(r[0] for r in db.execute("SELECT id FROM tasks WHERE status = 'working'"))

    def end_lost(self, task_id: str, error: str) -> bool:
        """The worker of a working task died: the agent may have done the work, so it is uncertain, not failed."""
        with self._db() as db:
            cur = db.execute(
                "UPDATE tasks SET status = 'uncertain', error = ?, updated = ? WHERE id = ? AND status = 'working'",
                (error, time.time(), task_id),
            )
            return cur.rowcount == 1

    def end_unstarted(self, max_age: float, error: str) -> int:
        """Fail tasks no worker picked up: nothing was sent, and a late worker cannot claim them any more."""
        now = time.time()
        with self._db() as db:
            cur = db.execute(
                "UPDATE tasks SET status = 'failed', error = ?, updated = ? WHERE status = 'submitted' AND created < ?",
                (error, now, now - max_age),
            )
            return cur.rowcount

    def lock_path(self, task_id: str, role: str) -> Path:
        """The file a worker ('run') or a waiting session ('watch') holds while it lives."""
        return self.path.parent / "live" / f"{task_id}.{role}"

    def forget_dead_locks(self) -> None:
        """Remove what killed processes left for tasks that have ended."""
        active = set(self.working_tasks())
        for path in (self.path.parent / "live").glob("k-*"):
            if path.stem not in active and liveness.held(path) is False:
                liveness.forget(path)

    # who is told when a task ends (see notice.py)

    def watch_task(self, task_id: str, session: str) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO task_watch (task, session) VALUES (?,?)", (task_id, session))

    def place_watches(self, session: str, folder: str) -> None:
        """Remember the folder of a session's tasks: a later session there takes over if this one is closed."""
        with self._db() as db:
            db.execute("UPDATE task_watch SET folder = ? WHERE session = ? AND folder = ''", (folder, session))

    def adopt_watches(self, session: str, folder: str, alive: Callable[[str], bool]) -> None:
        """A session that starts takes over what Claude has not read in its folder, unless a live one waits for it."""
        with self._db() as db:
            rows = db.execute(
                "SELECT task FROM task_watch WHERE seen = 0 AND notices < ? "
                "AND (session = ? OR (folder = ? AND folder != ''))",
                (MAX_NOTICES, session, folder),
            ).fetchall()
        orphans = [(session, r[0]) for r in rows if not alive(r[0])]
        with self._db() as db:
            db.executemany("UPDATE task_watch SET session = ?, told = 0 WHERE task = ?", orphans)

    def untold(self, session: str) -> tuple[str, ...]:
        """Tasks of this session whose end it has neither read nor been told."""
        with self._db() as db:
            rows = db.execute("SELECT task FROM task_watch WHERE seen = 0 AND told = 0 AND session = ?", (session,))
            return tuple(r[0] for r in rows)

    def unseen_ids(self) -> tuple[str, ...]:
        with self._db() as db:
            return tuple(r[0] for r in db.execute("SELECT task FROM task_watch WHERE seen = 0"))

    def task_seen(self, task_id: str) -> None:
        with self._db() as db:
            db.execute("UPDATE task_watch SET seen = 1 WHERE task = ?", (task_id,))

    def count_notice(self, task_ids: tuple[str, ...]) -> None:
        with self._db() as db:
            db.executemany(
                "UPDATE task_watch SET notices = notices + 1, told = 1 WHERE task = ?", [(t,) for t in task_ids]
            )

    def create_task(self, task_id: str, request: dict[str, Any], ref: str | None = None, digest: str = "") -> str:
        """Record a task and return its id: the existing one if ``ref`` already names a live task."""
        now = time.time()
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")  # two sends with the same ref cannot both create a task
            existing = _ref_hit(db, ref, digest) if ref else None
            if existing is None:
                db.execute(
                    "INSERT INTO tasks (id, created, updated, status, request) VALUES (?,?,?,?,?)",
                    (task_id, now, now, "submitted", json.dumps(request, ensure_ascii=False)),
                )
                if ref:
                    db.execute(
                        "INSERT OR REPLACE INTO task_refs (ref, task, digest) VALUES (?,?,?)", (ref, task_id, digest)
                    )
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()
        return existing or task_id

    def task_for_ref(self, ref: str, digest: str) -> str | None:
        with self._db() as db:
            return _ref_hit(db, ref, digest)

    def update_task(self, task_id: str, status: str, result: str = "", error: str = "") -> None:
        with self._db() as db:
            db.execute(
                "UPDATE tasks SET status = ?, result = ?, error = ?, updated = ? WHERE id = ?",
                (status, redact(result), redact(error), time.time(), task_id),
            )

    def claim_task(self, task_id: str) -> bool:
        """Move a submitted task to 'working'; False if something else already did."""
        with self._db() as db:
            cur = db.execute(
                "UPDATE tasks SET status = 'working', updated = ? WHERE id = ? AND status = 'submitted'",
                (time.time(), task_id),
            )
            return cur.rowcount == 1

    def get_task(self, task_id: str) -> Task | None:
        found = self._tasks("WHERE t.id = ?", (task_id,))
        return found[0] if found else None

    def recent_tasks(self, since: float, limit: int = 200) -> tuple[Task, ...]:
        """Background tasks created since ``since``, newest first."""
        return self._tasks("WHERE t.created >= ? ORDER BY t.created DESC, t.rowid DESC LIMIT ?", (since, limit))

    def _tasks(self, tail: str, args: tuple[Any, ...]) -> tuple[Task, ...]:
        with self._db() as db:
            rows = db.execute(
                "SELECT t.id, t.status, t.request, t.result, t.error, t.created, t.updated, r.ref "
                f"FROM tasks t LEFT JOIN task_refs r ON r.task = t.id {tail}",
                args,
            ).fetchall()
        return tuple(Task(r[0], r[1], json.loads(r[2]), *r[3:]) for r in rows)
