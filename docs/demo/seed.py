"""Fill a throwaway hail home with a made-up journal for the `hail tui` demo (docs/demo/tui.tape).

Usage: HAIL_HOME=<dir>/home HAIL_CONFIG=<dir>/agents.toml python docs/demo/seed.py
Everything here is fictional; never point it at a real hail home.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from unittest import mock

from hail.store import default_store

# `uv` stands in for two agents: it is there, so their dots are green, and the demo never sends them anything
AGENTS = """[agents.claude]
preset = "command"
command = "uv --version"

[agents.hermes]
preset = "command"
command = '"{python}" -I "{agent}" hermes'
max_calls_per_day = 40

[agents.openclaw]
preset = "command"
command = "uv --version"
"""

MINUTE, HOUR = 60, 3600
MESSAGES = (  # how long ago, thread, from, to, kind, text
    (26 * HOUR, "t-feed", "user", "openclaw", "ask", "Why is the bus feed empty since this morning?"),
    (26 * HOUR, "t-feed", "openclaw", "user", "error", "ssh: connect to host vps port 22: Connection timed out"),
    (9 * HOUR, "t-backup", "user", "openclaw", "ask", "Did last night's backup of the notes server finish?"),
    (9 * HOUR, "t-backup", "openclaw", "user", "reply", "Yes, 412 MB, checksum verified, kept 7 copies."),
    (40 * MINUTE, "t-scraper", "user", "hermes", "ask", "Is the bus feed scraper still running? Last file looks old."),
    (39 * MINUTE, "t-scraper", "hermes", "user", "reply", "It stopped at 06:12: the feed answers 503. Restarted."),
    (6 * MINUTE, "t-review", "user", "claude", "ask", "Review the diff of the exit-code change before I tag it."),
    (5 * MINUTE, "t-review", "claude", "user", "reply", "Two issues: no code 75 on SSH timeout, and the docs say 6."),
    (2 * MINUTE, "t-last", "user", "hermes", "ask", "Restart the scraper if the feed is back"),
    (1 * MINUTE, "t-last", "hermes", "user", "reply", "The feed is back, scraper restarted, 3 files so far."),
)


def main() -> int:
    config = os.environ.get("HAIL_CONFIG", "")
    if not config or not os.environ.get("HAIL_HOME"):
        print("set HAIL_HOME and HAIL_CONFIG to a throwaway directory first", file=sys.stderr)
        return 2
    agent = Path(__file__).with_name("agent.py").resolve().as_posix()
    Path(config).write_text(AGENTS.format(python=Path(sys.executable).as_posix(), agent=agent), encoding="utf-8")
    store, now = default_store(), time.time()
    for ago, thread, sender, recipient, kind, text in MESSAGES:
        with mock.patch("time.time", return_value=now - ago):
            store.add(thread, 1, sender, recipient, kind, "action", text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
