"""What agents delivered and have planned (`hail inbox`, `hail jobs`), for the page. Read-only for the agents."""

from __future__ import annotations

from typing import Any

from .. import feeds, jobs_inbox, watch
from ..board import one_line, plain
from ..config import Config
from ..jobs_inbox import feed_agents
from ..store import Store


def delivered(store: Store) -> dict[str, Any]:
    rows, errors = jobs_inbox.collect_inbox(feed_agents(), store, show_all=True)
    items = [
        {
            "agent": r["agent"],
            "id": str(r["id"]),
            "from": one_line(str(r.get("job_name") or r.get("job") or "")),
            "ts": _epoch(r.get("created")),
            "preview": one_line(str(r.get("preview") or "")),
            "seen": bool(r["seen"]),
        }
        for r in rows
    ]
    return {"items": items, "errors": [one_line(e) for e in errors]}


def planned(store: Store) -> dict[str, Any]:
    rows, errors = watch.look(feed_agents(), store, show_all=True)
    items = [
        {
            "agent": r["agent"],
            "id": one_line(str(r.get("id") or "")),
            "name": one_line(str(r.get("name") or "")),
            "schedule": one_line(str(r.get("schedule") or "")),
            "next": _epoch(r.get("next_run")),
            "last": _epoch(r.get("last_run")),
            "last_status": one_line(str(r.get("last_status") or "")),
            "active": jobs_inbox.active(r),
            "state": one_line(str(r.get("state") or "")),
            "problem": plain(str(r.get("problem") or "")),
        }
        for r in rows
    ]
    return {"items": items, "errors": [one_line(e) for e in errors]}


def read(store: Store, agent: str, item: str) -> str:
    return plain(jobs_inbox.item_text(agent, item, store))


def clear(store: Store) -> None:
    jobs_inbox.clear(None, store)


def has_any(config: Config) -> bool:
    return any(feeds.has_feed(a) for a in config.agents.values())


def _epoch(value: object) -> float:
    when = feeds.parse_time(value)
    return when.timestamp() if when else 0.0
