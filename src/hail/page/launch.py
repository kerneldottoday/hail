"""`hail` alone, or `hail open`: start the page and show it."""

from __future__ import annotations

import os
import sys

from ..access import is_agent
from ..errors import Refused, UsageError
from ..store import default_store

USAGE = "usage: hail open [--port N] [--no-browser]"


def by_hand() -> bool:
    """Somebody typed `hail` in a terminal: not a script, a pipe or an agent, which want the help text."""
    return not is_agent() and all(s is not None and s.isatty() for s in (sys.stdin, sys.stdout))


def cmd_open(argv: list[str], template: str) -> int:
    port, browser = _options(argv)
    if is_agent():
        raise Refused("the page is for a person: an agent uses the commands (hail help agents)")
    import webbrowser  # here: every other command starts without loading a web server

    from . import server

    with server.start(default_store(), template, port) as running:
        print(f"hail is open at {running.address}")
        if server.machine():
            number = running.site.server_address[1]
            print(f"From your own computer: ssh -L {number}:127.0.0.1:{number} <this server>, then open that address.")
        elif browser:
            webbrowser.open(running.address)
        print("Keep this window open. Ctrl+C closes the page; jobs already sent go on.", flush=True)
        running.wait()
    return 0


def _options(argv: list[str]) -> tuple[int, bool]:
    port, browser, rest = 0, True, list(argv)
    while rest:
        word = rest.pop(0)
        if word == "--no-browser":
            browser = False
        elif word == "--port" and rest and rest[0].isascii() and rest[0].isdigit() and int(rest[0]) < 65536:
            port = int(rest.pop(0))
        else:
            raise UsageError(USAGE)
    return port, browser and not os.environ.get("HAIL_NO_BROWSER")
