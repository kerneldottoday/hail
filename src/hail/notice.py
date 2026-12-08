"""Bring the end of a background task back into the Claude Code session that sent it.

The plugin runs ``hail _hook`` after each hail command, whenever Claude stops, and when a session starts. It waits
in the background and exits 2 once a task has ended, which wakes Claude. One run can only wake once: the next stop
starts the wait again for the other tasks. A session is told once about each task.

A written notice proves nothing (a session that is closing never reads it), so a task counts as read only when
Claude opens it with ``hail status``. Until then the next session that starts in the same folder takes it over, a few
times at most.

The notice never holds the agent's words: Claude reads those as the output of a command, not as a reminder from
its own system.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from typing import Any

from . import liveness, tasks
from .store import Store, Task

WAKE = 2  # exit code that makes Claude Code show stderr to Claude, even when the session is idle
POLL = 3.0  # seconds between two looks at the journal
GIVE_UP = tasks.STALE_AFTER - 600  # just before the hook's own timeout
ENDINGS = {
    "completed": "is completed",
    "failed": "failed",
    "uncertain": "ended without a sure result: part of the work may be done, check before sending it again",
}


def session(environ: Mapping[str, str]) -> str:
    """The Claude Code session running this command, or ''."""
    return environ.get("CLAUDE_CODE_SESSION_ID", "") if environ.get("CLAUDECODE") else ""


def register(store: Store, task_id: str, environ: Mapping[str, str]) -> None:
    """Remember which session sent a task, so its end can be brought back there."""
    sender = session(environ)
    if sender:
        store.watch_task(task_id, sender)


def opened(store: Store, task: Task, environ: Mapping[str, str]) -> None:
    """Claude has read how this task ended: no more notices. You reading it in a terminal does not count."""
    if session(environ) and task.status in ENDINGS:
        store.task_seen(task.id)


def hook(store: Store, raw: str, environ: Mapping[str, str], poll: float = POLL) -> int:
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    if not isinstance(event, dict):
        return 0
    current = str(event.get("session_id") or "")
    if not current:
        return 0
    folder = _folder(event, environ)
    store.place_watches(current, folder)
    if environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0":
        return 0  # a one-shot run (claude -p) would be blocked until the task ends: the next session is told
    if event.get("hook_event_name") == "SessionStart":
        store.adopt_watches(current, folder, lambda t: liveness.held(store.lock_path(t, "watch")) is True)
    with ExitStack() as locks:
        mine = _take(store, store.untold(current), locks)
        return _wait(store, mine, poll, _session_ended(environ)) if mine else 0


def _folder(event: dict[str, Any], environ: Mapping[str, str]) -> str:
    path = environ.get("CLAUDE_PROJECT_DIR") or str(event.get("cwd") or "")
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _session_ended(environ: Mapping[str, str]) -> Callable[[], bool]:
    """A hook that outlives its session would keep the next one from taking over its tasks."""
    pid = environ.get("CLAUDE_PID", "")
    return liveness.watch_process(int(pid) if pid.isdecimal() else os.getppid())


def _take(store: Store, ids: tuple[str, ...], locks: ExitStack) -> frozenset[str]:
    """The tasks no other run of this hook is already waiting for."""
    taken = set()
    for task_id in ids:
        for pause in (0.2, 0.0):  # twice: a session that starts touches the lock for an instant to see who waits
            try:
                locks.enter_context(liveness.hold(store.lock_path(task_id, "watch")))
            except liveness.AlreadyHeld:
                time.sleep(pause)
            else:
                taken.add(task_id)
                break
    return frozenset(taken)


def _wait(store: Store, mine: frozenset[str], poll: float, session_ended: Callable[[], bool]) -> int:
    deadline = time.monotonic() + GIVE_UP
    while time.monotonic() < deadline:
        if session_ended():
            return 0
        tasks.reap(store)
        waiting = [t for t in map(store.get_task, sorted(mine & set(store.unseen_ids()))) if t]
        ended = [t for t in waiting if t.status in ENDINGS]
        if ended:
            store.count_notice(tuple(t.id for t in ended))
            print("\n".join(_line(t) for t in ended), file=sys.stderr, flush=True)
            return WAKE
        if not waiting:  # all read meanwhile
            return 0
        time.sleep(poll)
    return 0


def _line(task: Task) -> str:
    who = task.request.get("agent") or f"skill {task.request.get('skill')}"
    minutes = max(round((task.updated - task.created) / 60), 1)
    return (
        f"hail: task {task.id} for {who} {ENDINGS[task.status]} ({minutes} min). "
        f"It was sent by Claude from this folder and its answer is unread: hail status {task.id}"
    )
