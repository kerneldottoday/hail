"""Reachability checks for `hail tui`, one daemon thread per agent so the screen never waits for SSH.

A probe can take up to the SSH timeout on a dead host. Daemon threads never hold the program open: `q` quits
at once, and a check still running is dropped. A probe that raises counts as "unreachable".
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable

from .config import Agent

Probe = Callable[[Agent], tuple[bool, str]]  # reachable?, detail; never sends the agent a message
Deliver = Callable[[str, bool], None]  # (agent, reachable): called from the probe's thread


class Prober:
    def __init__(self, probe: Probe, deliver: Deliver) -> None:
        self._probe = probe
        self._deliver = deliver
        self._lock = threading.Lock()
        self._running: frozenset[str] = frozenset()  # agents being checked right now

    def start(self, agents: Iterable[Agent]) -> None:
        """Check every agent not already being checked (a slow host is never probed twice at once)."""
        for agent in agents:
            with self._lock:
                if agent.name in self._running:
                    continue
                self._running = self._running | {agent.name}
            threading.Thread(target=self._one, args=(agent,), name=f"hail-probe-{agent.name}", daemon=True).start()

    def _one(self, agent: Agent) -> None:
        try:
            ok = bool(self._probe(agent)[0])
        except Exception:  # a probe that crashes means "unreachable", it never closes the screen
            ok = False
        with self._lock:
            self._running = self._running - {agent.name}
        self._deliver(agent.name, ok)
