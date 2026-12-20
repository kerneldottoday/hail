"""Driving `hail tui` without a terminal, for its tests."""

import asyncio

from rich.text import Text
from textual.widgets import Static

from hail.config import load_config
from hail.errors import HailError
from hail.tui import HailBoard
from hail.tui_log import Log
from hail.tui_views import Box, Rail, Threads

CONFIG = """
[agents.claude]
preset = "claude"

[agents.hermes]
preset = "hermes"
host = "vps"
max_calls_per_day = 40
aliases = ["herm"]
"""


def board(store, sent=None, probe=None, fail=None):
    def submit(agent, thread, message):
        if fail:
            raise HailError(fail)
        sent.append((agent, thread, message))
        return "k-1"

    return HailBoard(store, load_config(), submit, probe=probe)


def drive(app, steps, size=(120, 40)):
    """Run the app headless, give ``steps`` the pilot, return whatever it returns."""

    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            return await steps(pilot)

    return asyncio.run(go())


def after(app, *keys, look, size=(120, 40)):
    """Press these keys (a string longer than one key name is typed when it starts with '='), then look."""

    async def steps(pilot):
        for key in keys:
            await pilot.press(*(tuple(key[1:]) if key.startswith("=") else (key,)))
            await pilot.pause()
        return look()

    return drive(app, steps, size)


def titles(app):
    """The titles as they are drawn (`border_title` gives them back as markup)."""
    return tuple(app.query_one(zone)._border_title.plain for zone in ("#ask", "#content"))


def status(app):
    return str(app.query_one("#status", Static).render())


def lines(app, zone=Threads):
    """What the list (or the left column) shows, top to bottom."""
    table = app.query_one(zone)
    prompts = (table.get_option_at_index(i).prompt for i in range(table.option_count))
    return [p.plain.strip() for p in prompts if isinstance(p, Text)]


def log_text(app):
    return "\n".join(line.text.rstrip() for line in app.query_one(Log).lines)


def typed(app):
    return app.query_one(Box).value


def place(app):
    return type(app.focused).__name__


__all__ = ["CONFIG", "Rail", "after", "board", "drive", "lines", "log_text", "place", "status", "titles", "typed"]
