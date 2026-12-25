"""What `hail tui` shows, read from the journal and the agents file. Plain data: no Textual here."""

from __future__ import annotations

import re
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from .config import DEFAULT_TIMEOUT, Agent, Config
from .envelope import USER
from .jobs_inbox import clean
from .runner import advice_enforced
from .store import DAY, Event, Message, Store, Task, ThreadSummary

AGENT_KINDS = frozenset({"reply", "error", "uncertain"})  # written by an agent: shown as untrusted
PENDING_MARGIN = 60  # seconds past an agent's timeout before an unanswered ask stops counting as "in progress"
CHECK_DAYS = 7  # how long a failed or uncertain thread stays in "To check"
REORDER = re.compile("[\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # invisible, can reorder what is shown
AT_ONCE = 5  # seconds: questions this close to each other were asked together
NO_ANSWER = "no answer came back: the agent may have done part of the work"

# where a thread stands
RUNNING, DONE, FAILED, UNSURE, IDLE = "running", "done", "failed", "uncertain", "idle"
ENDS = {"reply": DONE, "error": FAILED, "uncertain": UNSURE}
TASK_STATES = {"submitted": RUNNING, "working": RUNNING, "completed": DONE, "failed": FAILED, "uncertain": UNSURE}
WORST_FIRST = (RUNNING, FAILED, UNSURE, DONE)

# views of the left column (or AGENT_PREFIX + name)
ALL, CHECK, STOPPED, AGENT_PREFIX = "all", "check", "stopped", "agent:"


@dataclass(frozen=True)
class ThreadRow:
    thread: str
    title: str  # what was asked first
    agents: tuple[str, ...]  # who took part, besides you
    state: str
    last_ts: float = 0.0  # epoch seconds of the last message
    stopped: bool = False
    from_others: int = 0  # messages written by agents or other senders (what can be unread)
    others_ts: float = 0.0  # when the last of them came
    note: str = ""  # why it has no answer, when the journal does not say


@dataclass(frozen=True)
class Line:
    id: int
    ts: float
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


def recent_tasks(store: Store, now: float) -> dict[str, Task]:
    """The latest background task of each thread."""
    found: dict[str, Task] = {}
    for task in store.recent_tasks(now - CHECK_DAYS * DAY):
        found.setdefault(str(task.request.get("thread")), task)
    return found


def pending(store: Store, config: Config, now: float, tasks: Mapping[str, Task] | None = None) -> Pending:
    """Asks still in progress: not answered, and younger than the agent's limit plus a margin.

    Read from the journal, so it covers asks from any terminal, the TUI, MCP or a background task.
    The limit is task_timeout in a thread with a background task running, timeout otherwise.
    A worker that died leaves its ask unanswered: it stops counting as soon as its task is known to have ended.
    """
    longest = max((*(a.task_timeout for a in config.agents.values()), DEFAULT_TIMEOUT))
    asks = store.unanswered(now - longest - PENDING_MARGIN)
    background = store.active_threads() if asks else frozenset()
    live = tuple(
        (thread, agent)
        for thread, agent, ts in asks
        if ts >= now - _limit(config.agents.get(agent), thread in background) - PENDING_MARGIN
        and not _ended_since(ts, (tasks or {}).get(thread))
    )
    return Pending(frozenset(a for _, a in live), frozenset(t for t, _ in live))


def _ended_since(ts: float, task: Task | None) -> bool:
    return task is not None and TASK_STATES.get(task.status) != RUNNING and task.updated >= ts


def _limit(agent: Agent | None, background: bool) -> int:
    if agent is None:
        return DEFAULT_TIMEOUT
    return agent.task_timeout if background else agent.timeout + (agent.check_timeout if agent.checks else 0)


def thread_rows(
    store: Store,
    limit: int,
    keep: str | None = None,
    among: frozenset[str] | None = None,
    waiting: Collection[str] = frozenset(),
    tasks: Mapping[str, Task] | None = None,
) -> tuple[ThreadRow, ...]:
    """The latest threads (only those ``among`` if given), newest first; ``keep`` (the open one) is always there.

    ``tasks`` adds the ones sent in the background that have not reached the journal (yet, or ever).
    """
    tasks = tasks or {}
    # Read before the threads: a job that reaches the journal in between is in both, never in neither.
    asked = store.outline({t for t in tasks if among is None or t in among or t == keep})
    threads = store.threads(limit, among=among)
    if keep and keep not in {t.thread for t in threads}:
        threads += store.threads(1, only=keep)
    listed = {t.thread for t in threads}
    events = store.outline(listed)
    opening = store.opening_words([first.id for e in events.values() if (first := _first_ask(e))])
    written = tuple(_row(t, events[t.thread], opening, t.thread in waiting, tasks.get(t.thread)) for t in threads)
    sent = tuple(_unwritten(t, tasks[t]) for t, before in asked.items() if not before and t not in listed)
    return tuple(sorted((*sent, *written), key=lambda r: -r.last_ts))


def _first_ask(events: Sequence[Event]) -> Event | None:
    return next((e for e in events if e.kind in ("ask", "refused", "human")), None)


def _row(
    t: ThreadSummary, events: Sequence[Event], opening: Mapping[int, str], waiting: bool, task: Task | None
) -> ThreadRow:
    first = _first_ask(events)
    others = [e.ts for e in events if e.sender != USER]
    state, asked = thread_state(events, waiting)
    note, last = NO_ANSWER if state == UNSURE and asked else "", float(t.last)
    if task and task.status != "completed":
        never_written = task.created > last  # a follow-up the journal does not have (yet, or ever)
        lost = bool(asked) and task.created <= asked <= task.updated and not waiting
        # The answer is in the journal before hail has looked at the work: only the task knows what came of it.
        latest = max((e.ts for e in events if e.kind == "ask"), default=0.0)
        now = TASK_STATES.get(task.status, UNSURE)
        differs = now != state and (now == RUNNING or task.updated >= latest)
        if never_written or lost or differs:
            state, note = now, task.error
            last = max(last, task.created)
    title = one_line(opening.get(first.id, "")) if first else ""
    return ThreadRow(
        clean(t.thread),
        title,
        _people({n for e in events for n in (e.sender, e.recipient)}),
        state,
        last,
        t.stopped,
        len(others),
        max(others, default=0.0),
        one_line(note),
    )


def _unwritten(thread: str, task: Task) -> ThreadRow:
    """A background task that wrote nothing in the journal: just sent, or it could not start."""
    who = str(task.request.get("agent") or task.request.get("skill") or "")
    return ThreadRow(
        clean(thread),
        one_line(str(task.request.get("message", ""))),
        _people({who}),
        TASK_STATES.get(task.status, UNSURE),
        task.created,
        note=one_line(task.error),
    )


def thread_state(events: Sequence[Event], waiting: bool) -> tuple[str, float]:
    """(where the thread stands, when the question still without an answer was asked or 0), judged on its last one.

    Only the questions of whoever opened the thread count: an agent consulting another one is its own business.
    Several agents asked at once (a council): the thread runs until the last answer, then the worst one is shown.
    """
    root = next((e.sender for e in events if e.kind in ("ask", "refused")), None)
    asked = 0.0
    found: dict[str, str] = {}
    for e in events:
        if e.sender == root and e.kind in ("ask", "refused"):
            together = found if e.ts - asked < AT_ONCE else {}
            found, asked = {**together, e.recipient: "open" if e.kind == "ask" else FAILED}, e.ts
        elif e.kind in ENDS and e.sender in found:
            found[e.sender] = ENDS[e.kind]  # a missing file comes as an error after the reply: the last one counts
    states = {(RUNNING if waiting else UNSURE) if s == "open" else s for s in found.values()}
    return next((s for s in WORST_FIRST if s in states), IDLE), asked if "open" in found.values() else 0.0


def plain(text: str) -> str:
    """Journal text as it can be shown: no terminal sequence, nothing that changes the order of the letters."""
    return REORDER.sub("", clean(text))


def one_line(text: str) -> str:
    return " ".join(plain(text).split())


def in_view(row: ThreadRow, key: str, now: float) -> bool:
    """Whether a thread belongs in a view of the left column."""
    if key == RUNNING:
        return row.state == RUNNING
    if key == CHECK:
        return row.state in (FAILED, UNSURE) and row.last_ts >= now - CHECK_DAYS * DAY
    if key == STOPPED:
        return row.stopped
    if key.startswith(AGENT_PREFIX):
        return key[len(AGENT_PREFIX) :] in row.agents
    return True


def _people(names: set[str]) -> tuple[str, ...]:
    # a council's header names several agents at once ("a, b"): the agents also appear on their own
    return tuple(sorted(plain(n) for n in names if n and n != USER and "," not in n))


def message_lines(store: Store, thread: str, after: int = 0) -> tuple[Line, ...]:
    """The thread's messages, or only those newer than message id ``after``."""
    return tuple(_line(m) for m in store.thread(thread, after))


def _line(m: Message) -> Line:
    sender = "you" if m.sender == USER else m.sender
    asks = m.kind not in AGENT_KINDS and m.recipient  # "hermes → you" on every answer says nothing
    who = f"{sender} → {m.recipient}" if asks else sender
    untrusted = m.kind in AGENT_KINDS and m.sender != USER
    return Line(m.id, m.ts, m.hop, m.kind, plain(who), m.mode, plain(m.text), untrusted)


def reply_target(messages: Sequence[Message]) -> str | None:
    """Who a reply goes to: the agent you asked last in the thread, else the one its first author asked last."""
    asks = [m for m in messages if m.kind == "ask" and m.recipient and m.recipient != USER]
    yours = [m for m in asks if m.sender == USER] or [m for m in asks if m.sender == asks[0].sender]
    return yours[-1].recipient if yours else None


def first_choice(store: Store, config: Config) -> str | None:
    """The agent a message goes to when none was picked: the one you asked last, else the first configured."""
    asked = (a for a in store.asked_by(USER) if a in config.agents)
    return next(asked, next(iter(config.agents), None))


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
