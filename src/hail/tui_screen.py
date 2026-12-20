"""What `hail tui` shows: the zones, their content from the journal, their titles (the keys are in tui.py)."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.widgets import Static

from . import board, tui_keys, tui_logo, tui_names, tui_state
from .board import AGENT_PREFIX
from .config import Config
from .store import Store
from .tui_data import Feed
from .tui_log import Log
from .tui_names import Names
from .tui_probe import Probe, Prober
from .tui_views import CSS, THEME, Agents, Box, Label, Rail, Row, Threads

Submit = Callable[[str, str, str], str]  # (agent, thread, message) -> task id
REFRESH_SECONDS = 3.0
PROBE_SECONDS = 60.0
SHIMMER_SECONDS = 0.08
SAY_SECONDS = 8.0
JOURNAL_ERRORS = (sqlite3.Error, OSError)


class BoardScreen(App[None]):
    TITLE = "hail"
    ENABLE_COMMAND_PALETTE = False
    CSS = CSS

    def __init__(self, store: Store, config: Config, submit: Submit, probe: Probe | None = None) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.theme = THEME.name
        self.store = store
        self.config = config
        self.submit = submit
        self.probe = probe
        self.feed = Feed(store, config)
        self.view = board.ALL
        self.current: str | None = None  # the open thread
        self.agent: str | None = None  # who a new message goes to
        self._reply_to: str | None = None  # fixed when the thread is opened, whatever happens in it meanwhile
        self._searching = False
        self._show_agents = False
        self._names_shut = False  # escape closed the list of names, until the next letter
        self._drafts: dict[str, str] = {}  # text left in the box, by thread ("" = a new message)
        self._reach: dict[str, bool] = {}  # agent -> reachable, from the last background check
        self._prober = Prober(probe, self._deliver) if probe is not None else None
        self._said_at = 0.0
        self._warned = False  # told that quitting loses an unsent message
        self._step = 0

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Label("hail", id="name")
            yield Static("", id="status")
        with Horizontal(id="body"):
            yield Rail()
            with Vertical():
                with Vertical(id="ask"):
                    yield Names()
                    with Horizontal(id="line"):
                        yield Label("❯ ")
                        yield Box(placeholder="Type a message…")
                with Vertical(id="content"):
                    yield Threads()
                    yield Log()
                    yield Static("", id="note")
                    yield Agents()
                    yield Static("", id="empty")
        yield Label("", id="hints")

    def on_mount(self) -> None:
        self.query_one(Rail).styles.width = tui_state.rail_width(tuple(self.config.agents))
        self.action_reload()
        self.query_one(Box).focus()
        self.set_interval(REFRESH_SECONDS, self.action_reload)
        self.set_interval(SHIMMER_SECONDS, self._shimmer)
        if self._prober is not None:
            self._start_probe()
            self.set_interval(PROBE_SECONDS, self._start_probe)

    def on_resize(self) -> None:
        self.query_one(Log).restart()  # its lines were wrapped to the old width
        self.call_after_refresh(self.action_reload)

    # data ------------------------------------------------------------------------------

    def action_reload(self) -> None:
        if not self.query(Box):  # a timer or a late event while the screen closes
            return
        try:
            self._load()
        except JOURNAL_ERRORS as exc:  # a busy or missing journal must not close the screen
            self._say(f"journal unavailable: {exc} (retrying)", wrong=True)

    def _load(self) -> None:
        now = time.time()
        self.feed.read(self.current, now)
        if self.agent is None:
            self.agent = board.first_choice(self.store, self.config)
        self._fill_rail(now)
        self._fill_list(now)
        if self._show_agents:
            self.query_one(Agents).fill(board.agent_rows(self.config, self.store))
        if self.current:
            self._fill_log(self.current)
        if now - self._said_at > SAY_SECONDS:
            self._say("")

    @property
    def _room(self) -> int:
        """Cells on one line of the right side, scrollbar left out."""
        return max(1, self.query_one("#content").content_size.width - 1)

    def _fill_rail(self, now: float) -> None:
        agents = tuple(self.config.agents)
        width = tui_state.rail_width(agents)
        lines: list[Row | None] = []
        for key, count in tui_state.rail(agents, self.feed.latest, now, self.view):
            name = key[len(AGENT_PREFIX) :]
            if key in tui_state.STATES and None not in lines:
                lines.append(None)  # a blank line between the places and the states
            reach, busy = self._reach.get(name), name in self.feed.busy
            lines.append((key, tui_state.rail_line(key, count, key == self.view, reach, busy, width)))
        rail = self.query_one(Rail)
        rail.fill(lines, rail.picked or self.view)  # the cursor may be ahead of the view: its event is on the way

    def _fill_list(self, now: float) -> None:
        rows = self.feed.view(self.view, now)
        table = self.query_one(Threads)
        names = tui_state.names_width(rows)
        lines = [(r.thread, tui_state.thread_line(r, self.feed.seen, now, self._room, names)) for r in rows]
        table.fill(lines, table.picked)
        self._arrange(len(rows))

    def _fill_log(self, thread: str) -> None:
        """Write the thread, or only what arrived since the last look (so the scroll stays put)."""
        log = self.query_one(Log)
        log.add(board.message_lines(self.store, thread, log.last_id), self._room)
        text, style = tui_state.thread_note(self.feed.row(thread))
        self.query_one("#note", Static).update(Text().append(text, style))  # Text(x, style): not the terminal's colour
        if self._reply_to is None:  # just sent: nobody had been asked in the journal yet
            self._reply_to = board.reply_target(self.store.thread(thread))
            self._name_box()

    # what is shown ---------------------------------------------------------------------------

    def _arrange(self, count: int) -> None:
        """Show the zone that fits: the agents, the open thread, the list, or a word when the list is empty."""
        opened = self.current is not None and not self._show_agents
        self.query_one(Agents).display = self._show_agents
        self.query_one(Log).display = opened
        self.query_one("#note").display = opened
        plain = not opened and not self._show_agents
        self.query_one(Threads).display = plain and count > 0
        empty = self.query_one("#empty", Static)
        empty.display = plain and count == 0
        if empty.display and not self._welcome:
            empty.update("no thread matches" if self.feed.query else "nothing here")
        self.query_one("#content").border_title = Content(self._content_title(count))
        self._name_box()

    @property
    def _welcome(self) -> bool:
        return not self.feed.latest and not self.feed.query

    def _content_title(self, count: int) -> str:
        if self._show_agents:
            return "Agents"
        if self.current is not None:
            row = self.feed.row(self.current)
            return row.title if row and row.title else self.current
        if self.feed.query:
            return f'Search "{self.feed.query}" ({count})'
        if self.view.startswith(AGENT_PREFIX):
            return f"{self.view[len(AGENT_PREFIX) :]} ({count})"
        return f"{'Latest' if self.view == board.ALL else tui_state.LABELS[self.view]} ({count})"

    def _suggest(self) -> None:
        """Above the line: the agents that `@…` can mean, while a name is being typed."""
        box, names = self.query_one(Box), self.query_one(Names)
        shut = self._searching or self._names_shut or not box.has_focus
        part = None if shut else tui_names.name_part(box.value, box.cursor_position)
        found = () if part is None else tui_names.matches(part, self.config.agents)
        agents = self.config.agents
        names.fill([(n, tui_names.name_line(n, agents[n].aliases, self._reach.get(n))) for n in found], names.picked)
        names.display = bool(found)

    def _name_box(self) -> None:
        """The title of the box always says where enter will send the text."""
        self._suggest()
        self._hint()
        ask, names = self.query_one("#ask"), self.query_one(Names)
        if self._searching:
            ask.border_title = "Search"
            return
        name, _ = tui_state.address(self.query_one(Box).value, self._reply_to if self.current else self.agent)
        known = names.picked if names.display else self._resolve(name)
        if known:
            ask.border_title = Content(f"{'Reply to' if self.current else 'Ask'} {known}")
        elif name:
            ask.border_title = Content(f"No agent named {name}")
        else:
            ask.border_title = "Nobody to reply to here" if self.current else "No agent yet: hail add"

    def _resolve(self, name: str | None) -> str | None:
        """The agent with this name or alias, if there is one."""
        known = self.config.resolve(name) if name else ""
        return known if known in self.config.agents else None

    def _shimmer(self) -> None:
        found = self.query("#empty")  # the timer can fire once more while the screen closes
        if found and found.first().display and self._welcome:
            self._step += 1
            found.first(Static).update(tui_logo.frame(self._step))

    def _say(self, text: str, wrong: bool = False) -> None:
        status = self.query_one("#status", Static)
        status.update(Text(text, no_wrap=True, overflow="ellipsis"))
        status.set_class(wrong, "wrong")
        self._said_at = time.time() if text else 0.0

    # the mouse: text selected in a thread, copied by ctrl+c ---------------------------------------

    def on_text_selected(self) -> None:
        if self.screen.get_selected_text():
            self._say("ctrl+c copies the selected text")

    def copy_to_clipboard(self, text: str) -> None:
        super().copy_to_clipboard(text)
        self._say("copied")

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        self._name_box()

    def _hint(self) -> None:
        here = self.focused
        if isinstance(here, Box):
            context = "search" if self._searching else ("reply" if self.current else "ask")
            context = "names" if self.query_one(Names).display else context
        else:
            places = ((Rail, "rail"), (Log, "log"), (Agents, "agents"))
            context = next((name for kind, name in places if isinstance(here, kind)), "list")
        self.query_one("#hints", Static).update(tui_keys.hint_line(context))

    # reachability, in a thread so a slow SSH never freezes the screen ---------------------------

    def _start_probe(self) -> None:
        if self._prober is not None:
            self._prober.start(self.config.agents.values())

    def _deliver(self, name: str, reachable: bool) -> None:
        """Called from a probe's thread: hand the result to the screen, unless it has closed."""
        if not self.is_running:
            return
        try:
            self.call_from_thread(self._probed, name, reachable)
        except RuntimeError:  # the screen closed in between
            pass

    def _probed(self, name: str, reachable: bool) -> None:
        self._reach = {**self._reach, name: reachable}
        self.action_reload()
