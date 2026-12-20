"""What `hail tui` read last from the journal: the threads, who works, what is new. No Textual here."""

from __future__ import annotations

import time

from . import board, tui_state
from .board import ThreadRow
from .config import Config
from .store import MAX_MATCHES, Store
from .tasks import reap

THREAD_LIMIT = 200


class Feed:
    def __init__(self, store: Store, config: Config) -> None:
        self.store = store
        self.config = config
        self.query: str | None = None  # the search, if any
        self.latest: tuple[ThreadRow, ...] = ()  # every recent thread
        self.listed: tuple[ThreadRow, ...] = ()  # the same, or those matching the search
        self.busy: frozenset[str] = frozenset()  # agents working on an ask
        self.seen: tui_state.Seen = {}
        self._started = time.time()
        self._found: frozenset[str] = frozenset()  # threads matching the search, up to message id _found_at
        self._found_at = 0

    def search(self, query: str | None) -> None:
        self.query, self._found, self._found_at = query, frozenset(), 0

    def read(self, current: str | None, now: float) -> None:
        """Read the journal again. ``current`` is the open thread: always listed, always seen."""
        if self.store.count_active_tasks():
            reap(self.store)  # a worker that died must not look busy
        tasks = board.recent_tasks(self.store, now)
        pending = board.pending(self.store, self.config, now, tasks)

        def rows(keep: str | None = None, among: frozenset[str] | None = None) -> tuple[ThreadRow, ...]:
            return board.thread_rows(self.store, THREAD_LIMIT, keep, among, pending.threads, tasks)

        self.latest = rows(keep=current)
        self.listed = rows(among=self._matching(self.query)) if self.query else self.latest
        self.busy = pending.agents
        self.seen = tui_state.mark_seen(self.seen, (*self.listed, *self.latest), current, self._started)

    def _matching(self, query: str) -> frozenset[str]:
        """Threads matching the search; only messages newer than the last look are read again."""
        found, top = self.store.matching_threads(query, after=self._found_at)
        if top != self._found_at:
            if len(self._found | found) > MAX_MATCHES:  # too many to add up: start over from the most recent
                found, top = self.store.matching_threads(query)
                self._found = frozenset()
            self._found, self._found_at = self._found | found, top
        return self._found

    def view(self, key: str, now: float) -> tuple[ThreadRow, ...]:
        return tuple(r for r in self.listed if board.in_view(r, key, now))

    def row(self, thread: str) -> ThreadRow | None:
        return next((r for r in (*self.latest, *self.listed) if r.thread == thread), None)
