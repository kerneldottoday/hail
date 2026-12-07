"""What `hail tui` shows, read from the journal and the agents file. Plain data: no Textual here."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

from .config import DEFAULT_TIMEOUT, Agent, Config
from .envelope import USER
from .jobs_inbox import clean
from .runner import advice_enforced
from .store import DAY, Message, Store

AGENT_KINDS = frozenset({"reply", "error", "uncertain"})  # written by an agent: shown as untrusted
PENDING_MARGIN = 60  # seconds past an agent's timeout before an unanswered ask stops counting as "in progress"


@dataclass(frozen=True)
class ThreadRow:
    thread: str
    last: str
    messages: int
    stopped: bool
    agents: str  # who took part, besides you
    last_ts: float = 0.0  # epoch seconds of the last message (for the "Today" folder)
    from_others: int = 0  # messages written by agents or other senders (what can be unread)
    waiting: bool = False  # an agent was asked here and has not answered yet


@dataclass(frozen=True)
class FolderRow:
    key: str  # ALL, STOPPED, TODAY or AGENT_PREFIX + name
    label: str
    count: int


ALL, STOPPED, TODAY, AGENT_PREFIX = "all", "stopped", "today", "agent:"


@dataclass(frozen=True)
class Line:
    id: int
    when: str
    hop: int
    kind: str
    who: str
    mode: str
    text: str
    untrusted: bool


@dataclass(frozen=True)
class AgentRow:
    name: str
    preset: str
    where: str
    skills: str
    advice_enforced: bool
    calls_today: int
    daily_cap: int | None


@dataclass(frozen=True)
class Pending:
    agents: frozenset[str]  # agents working on an ask right now
    threads: frozenset[str]  # threads waiting for one of them


def pending(store: Store, config: Config, now: float) -> Pending:
    """Asks still in progress: not answered, and younger than the agent's limit plus a margin.

    Read from the journal, so it covers asks from any terminal, the TUI, MCP or a background task.
    The limit is task_timeout in a thread with a background task running, timeout otherwise.
    A worker that died leaves its ask unanswered: it stops counting once that limit has passed.
    """
    longest = max((*(a.task_timeout for a in config.agents.values()), DEFAULT_TIMEOUT))
    asks = store.unanswered(now - longest - PENDING_MARGIN)
    background = store.active_threads() if asks else frozenset()
    live = tuple(
        (thread, agent)
        for thread, agent, ts in asks
        if ts >= now - _limit(config.agents.get(agent), thread in background) - PENDING_MARGIN
    )
    return Pending(frozenset(a for _, a in live), frozenset(t for t, _ in live))


def _limit(agent: Agent | None, background: bool) -> int:
    if agent is None:
        return DEFAULT_TIMEOUT
    return agent.task_timeout if background else agent.timeout


def thread_rows(
    store: Store,
    limit: int,
    keep: str | None = None,
    among: frozenset[str] | None = None,
    waiting: frozenset[str] = frozenset(),
) -> tuple[ThreadRow, ...]:
    """The latest threads (only those ``among`` if given); ``keep`` (the open one) is added at the end if missing."""
    threads = store.threads(limit, among=among)
    if keep and keep not in {t.thread for t in threads}:
        threads += store.threads(1, only=keep)
    people = store.participants(tuple(t.thread for t in threads))
    return tuple(
        ThreadRow(
            clean(t.thread),
            time.strftime("%m-%d %H:%M", time.localtime(t.last)),
            t.count,
            t.stopped,
            _people(people.get(t.thread, set())),
            float(t.last),
            t.from_others,
            t.thread in waiting,
        )
        for t in threads
    )


def _parts(row: ThreadRow) -> frozenset[str]:
    return frozenset(row.agents.split(", ")) if row.agents else frozenset()


def _midnight(now: float) -> float:
    # no mktime: it overflows on Windows for early timestamps; a DST shift moves this by an hour at most
    day = time.localtime(now)
    return now - (day.tm_hour * 3600 + day.tm_min * 60 + day.tm_sec)


def in_folder(row: ThreadRow, key: str, now: float) -> bool:
    """Whether a thread belongs in a folder of the left pane."""
    if key == STOPPED:
        return row.stopped
    if key == TODAY:
        return row.last_ts >= _midnight(now)
    if key.startswith(AGENT_PREFIX):
        return key[len(AGENT_PREFIX) :] in _parts(row)
    return True


def folder_rows(rows: Sequence[ThreadRow], agents: Sequence[str], now: float, keep: str = ALL) -> tuple[FolderRow, ...]:
    """All, one folder per agent (configured ones first, then any other seen in the threads), Stopped, Today.

    ``keep`` (the selected folder) stays listed, with 0 threads, when its agent left the latest threads.
    """
    kept = {keep[len(AGENT_PREFIX) :]} if keep.startswith(AGENT_PREFIX) else set()
    seen = sorted((set().union(*(_parts(r) for r in rows)) | kept) - set(agents))
    keys = (ALL, *(AGENT_PREFIX + n for n in (*agents, *seen)), STOPPED, TODAY)
    labels = {ALL: "All", STOPPED: "Stopped", TODAY: "Today"}
    return tuple(
        FolderRow(k, labels.get(k, k[len(AGENT_PREFIX) :]), sum(in_folder(r, k, now) for r in rows)) for k in keys
    )


def _people(names: set[str]) -> str:
    # a council's header names several agents at once ("a, b"): the agents also appear on their own
    return clean(", ".join(sorted(n for n in names if n != USER and "," not in n)))


def message_lines(store: Store, thread: str, after: int = 0) -> tuple[Line, ...]:
    """The thread's messages, or only those newer than message id ``after``."""
    return tuple(_line(m) for m in store.thread(thread, after))


def _line(m: Message) -> Line:
    who = f"{m.sender} → {m.recipient}" if m.recipient else m.sender
    untrusted = m.kind in AGENT_KINDS and m.sender != USER
    when = time.strftime("%m-%d %H:%M:%S", time.localtime(m.ts))
    return Line(m.id, when, m.hop, m.kind, clean(who), m.mode, clean(m.text), untrusted)


def reply_target(messages: Sequence[Message]) -> str | None:
    """The agent asked last in a thread: who a reply from the TUI goes to."""
    for m in reversed(messages):
        if m.kind == "ask" and m.recipient and m.recipient != USER:
            return m.recipient
    return None


def agent_rows(config: Config, store: Store) -> tuple[AgentRow, ...]:
    since = time.time() - DAY
    return tuple(
        AgentRow(
            name=a.name,
            preset=a.preset,
            where=a.host or "local",
            skills=", ".join(a.skills),
            advice_enforced=advice_enforced(a),
            calls_today=store.asks_to(a.name, since),
            daily_cap=a.max_calls_per_day,
        )
        for a in config.agents.values()
    )
