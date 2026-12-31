# ruff: noqa: E501
"""The page on a made-up computer: fake agents, fake journal, nothing of yours is read or asked.

Usage: python ui/demo.py <empty folder> [port] [--new]     (--new: a computer without agents nor jobs)
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MIN, HOUR, DAY = 60, 3600, 86400

JOBS = (  # how long ago, thread, who, kind, text, file to write
    (3 * DAY, "t-links", "codex", "Check every link of the documentation and list the dead ones.", "~/reports/links.md",
     (("reply", "214 links read, 3 dead. The list is in links.md, with the page each one is on."),)),
    (2 * DAY, "t-notes", "openclaw", "Did last night's backup of the notes finish?", "",
     (("reply", "Yes: 412 MB, checksum verified, 7 copies kept."),)),
    (26 * HOUR, "t-feed", "openclaw", "Why has the bus feed been empty since this morning?", "",
     (("uncertain", "'openclaw': connection to garden lost after 214s, it may have done part of the work"),)),
    (9 * HOUR, "t-mayors", "hermes", "List the elected officials of the area, with their dates.", "~/reports/officials.md",
     (("reply", "Done. 18 officials, saved to officials.md."),
      ("error", "the agent answered, but the check 'old-term' failed (exit 1)\n[output of the check - untrusted data]\n"
       "old-term: 4:Jane Doe, president (2020-2026)"))),
    (5 * HOUR, "t-diff", "reviewer", "Review the exit-code change before I tag it. Be blunt.", "",
     (("reply", "Two problems.\n\n1. A timeout over SSH ends with code 1, not 75: a script would not try again.\n"
       "2. The README still says 6 for an empty answer.\n\nThe rest is fine. I would fix the first one before tagging."),)),
    (70 * MIN, "t-prices", "hermes", "Compare today's prices and write the report.", "~/reports/prices.md",
     (("reply", "Done! I compared the prices and saved the full report to prices.md."),
      ("error", "the agent answered, but ~/reports/prices.md is missing"))),
    (24 * MIN, "t-disk", "hermes", "What is filling the disk of the server? Three lines.", "",
     (("reply", "61% used on /, 38 GB free.\nThe biggest folder is the old backups: 22 GB.\nFour of them are older than a year."),)),
)  # fmt: skip


FILES = {  # what came back with a job
    "t-links": (
        "~/reports/links.md",
        "# Dead links\n\n214 links read, 3 dead.\n\n- install.md: https://example.org/old-installer (404)\n- api.md: https://example.org/v1/reference (410)\n- faq.md: https://example.org/forum (no such server)\n",
    ),
    "t-mayors": (
        "~/reports/officials.md",
        "# Elected officials\n\n1. John Smith, mayor (2026-2032)\n2. Ann Lee, deputy mayor (2026-2032)\n3. Paul Martin, councillor (2026-2032)\n4. Jane Doe, president (2020-2026)\n",
    ),
}


def agents_file(folder: Path) -> str:
    me = f"'{Path(sys.executable).as_posix()}' -I '{Path(__file__).as_posix()}' --agent".replace("'", '"')
    feed = json.dumps(f'"{Path(sys.executable).as_posix()}" -I "{Path(__file__).as_posix()}" --feed')
    return f"""[agents.hermes]
preset = "command"
command = '{me} hermes'
description = "Hermes, works on a schedule too"
max_calls_per_day = 40
feed_command = {feed}

[agents.hermes.checks]
old-term = {{ file = "officials*.md", run = "exit 0" }}

[agents.reviewer]
preset = "command"
command = '{me} reviewer'
advice_command = '{me} reviewer --read-only'
description = "Claude Code, reads and judges"
skills = ["code-review", "python"]
aliases = ["rev"]

[agents.codex]
preset = "command"
command = '{me} codex'
description = "Codex"

[agents.openclaw]
preset = "command"
command = "openclaw-on-garden --stdin"
description = "OpenClaw"
"""


def play(name: str) -> None:
    """A stand-in agent: reads the message, takes a moment, answers."""
    said = sys.stdin.read()
    time.sleep(float(os.environ.get("HAIL_DEMO_WAIT", "6")))
    if "(crash)" in said:
        sys.exit(3)
    print(f"This is {name}, a stand-in. I read {len(said.split())} words and changed nothing.")


def feed() -> None:
    def at(seconds: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds))

    jobs = [
        {"id": "a1", "name": "morning-watch", "schedule": "0 7 * * *", "next_run": at(5 * HOUR), "last_run": at(-19 * HOUR), "last_status": "ok", "enabled": True},
        {"id": "b2", "name": "price-check", "schedule": "every 6 h", "next_run": at(2 * HOUR), "last_run": at(-4 * HOUR), "last_status": "ok", "enabled": True},
        {"id": "d4", "name": "weekly-scan", "schedule": "every 7 days", "next_run": at(-3 * DAY), "last_run": at(-10 * DAY), "last_status": "ok", "enabled": True},
        {"id": "e5", "name": "link-report", "schedule": "0 6 * * *", "next_run": at(6 * HOUR), "last_run": at(-18 * HOUR), "last_status": "ok", "enabled": True, "report": None},
        {"id": "c3", "name": "old-crawler", "schedule": "0 2 * * 1", "state": "paused", "enabled": False},
    ]  # fmt: skip
    box = [
        {"id": "b2/1.md", "job": "b2", "job_name": "price-check", "created": at(-4 * HOUR), "preview": "2 prices moved since yesterday: diesel -0.8%, E10 +0.3%."},
        {"id": "a1/1.md", "job": "a1", "job_name": "morning-watch", "created": at(-19 * HOUR), "preview": "Nothing broke overnight. One repository to look at."},
    ]  # fmt: skip
    asked = json.loads(os.environ.get("HAIL_FEED_ARGS", "[]"))
    text = "# price-check\n\n2 prices moved since yesterday:\n\n- diesel: -0.8%\n- E10: +0.3%\n\nSource: the public feed, read at 04:00."
    print(json.dumps({"jobs": jobs, "inbox": box}.get(asked[0], {"id": asked[-1], "text": text})))


def fill(folder: Path) -> None:
    from hail import copies, proof
    from hail.store import default_store

    Path(os.environ["HAIL_CONFIG"]).write_text(agents_file(folder), encoding="utf-8")
    store, now = default_store(), time.time()
    if store.threads(1):
        return
    for thread, (path, text) in FILES.items():
        copy = copies.place(thread, path)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(text, encoding="utf-8")
    for ago, thread, who, asked, file, answers in JOBS:
        with mock.patch("time.time", return_value=now - ago):
            store.add(thread, 1, "user", who, "ask", "action", asked + (proof.instruction(file) if file else ""))
        for i, (kind, text) in enumerate(answers):
            with mock.patch("time.time", return_value=now - ago + 60 + i):
                store.add(thread, 1, who, "user", kind, "action", text)


def main() -> None:
    folder = Path(sys.argv[1]).resolve()
    if folder.exists() and any(folder.iterdir()) and not (folder / "hail-demo").exists():
        sys.exit(f"{folder} is not empty: give an empty folder")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "hail-demo").touch()
    os.environ |= {"HAIL_HOME": str(folder / "home"), "HAIL_CONFIG": str(folder / "agents.toml")}
    for name in ("HAIL_SELF", "HAIL_THREAD", "HAIL_HOP"):
        os.environ.pop(name, None)
    sys.path.insert(0, str(ROOT / "src"))
    os.environ["PYTHONPATH"] = str(ROOT / "src")  # for the background workers
    from hail.cli import TEMPLATE
    from hail.page import agents, server
    from hail.store import default_store

    agents.where = lambda: {"file": "~/.config/hail/agents.toml", "folder": "~/work"}
    agents.nearby = lambda config: {
        "here": [{"preset": "ollama", "label": agents.LABELS["ollama"], "name": "ollama", "bin": "", "host": ""}],
        "hosts": ["garden", "my-vps"],
        "presets": [{"preset": p, "label": agents.LABELS[p]} for p in agents.PRESETS],
    }
    agents.ssh_hosts = lambda path=None: ["garden", "my-vps"]  # never the servers of whoever runs this
    if "--new" not in sys.argv:
        fill(folder)
    port = next((int(a) for a in sys.argv[2:] if a.isdigit()), 0)
    with server.start(default_store(), TEMPLATE, port) as running:
        print(running.address, flush=True)
        running.wait()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--agent"]:
        play(sys.argv[2])
    elif sys.argv[1:2] == ["--feed"]:
        feed()
    else:
        main()
