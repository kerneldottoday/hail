"""`hail tui`: write to your agents and read their answers on one screen (needs the 'tui' extra: Textual).

It opens on a box at the bottom: type, press enter, the message goes to the agent named on it. Left: what to show (every
thread, one agent, what runs, what went wrong). Right: the threads, newest first, or the open one. The bottom
line gives the keys that matter where you are, `?` gives them all.

Reads the journal (~/.hail/hail.db) and the agents file (once, at start); never logs in anywhere. A message
goes out as a background task, so the screen never waits for an agent. Everything that comes from the journal
is shown as plain text (rich Text), never parsed as markup.
"""

from __future__ import annotations

from textual import on
from textual.widgets import Input, OptionList

from . import board, tui_names, tui_state
from .board import AGENT_PREFIX
from .envelope import new_thread_id
from .errors import HailError
from .tui_log import Log
from .tui_names import Names
from .tui_screen import JOURNAL_ERRORS, BoardScreen
from .tui_views import Agents, Box, KeysScreen, Rail, Threads

SOON = 0.8  # after sending: time for the worker to write in the journal


class HailBoard(BoardScreen):
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("question_mark,f1", "keys", "Keys"),
        ("escape", "leave", "Back"),
        ("slash", "search", "Search"),
        ("n", "new", "New message"),
        ("r,i", "reply", "Reply"),
        ("s", "toggle_stop", "Stop/resume"),
        ("a", "toggle_agents", "Agents"),
        ("g", "reload", "Refresh"),
        ("0", "focus_rail", "Left column"),
        ("1,2", "focus_content", "Threads"),
    ]

    # moving around -----------------------------------------------------------------------------

    def action_focus_rail(self) -> None:
        self.query_one(Rail).focus()

    def action_focus_content(self) -> None:
        for zone in (self.query_one(Agents), self.query_one(Log), self.query_one(Threads)):
            if zone.display:
                zone.focus()
                return
        self.query_one(Box).focus()

    def action_box_down(self) -> None:
        if self.query_one(Names).display:
            self.query_one(Names).action_cursor_down()
        else:
            self._leave_box(1)

    def action_box_up(self) -> None:
        if self.query_one(Names).display:
            self.query_one(Names).action_cursor_up()
        else:
            self._leave_box(-1)

    def _leave_box(self, step: int) -> None:
        """Scroll the open thread, or go to the newest one: up or down, it is the one you want."""
        if self.current:
            self.query_one(Log).scroll_relative(y=step, animate=False)
        elif self.query_one(Threads).display:
            self.query_one(Threads).action_first()
            self.query_one(Threads).focus()

    def action_box_tab(self) -> None:
        if self.query_one(Names).display:
            self._pick_name()
        else:
            self.screen.focus_next()

    async def action_quit(self) -> None:
        """Quit, but not over an unsent message without a word."""
        box = self.query_one(Box)
        unsent = any(self._drafts.values()) or (box.value.strip() and not self._searching)
        if unsent and not self._warned:
            self._warned = True
            self._say("a message is not sent yet: quit again to lose it", wrong=True)
            return
        self.exit()

    def action_keys(self) -> None:
        self.push_screen(KeysScreen())

    @on(OptionList.OptionHighlighted, "Rail")
    def _view_picked(self, event: OptionList.OptionHighlighted) -> None:
        rail = self.query(Rail)
        if rail and event.option_id == rail.first().picked and event.option_id not in (None, self.view):
            self.show_view(str(event.option_id))

    @on(OptionList.OptionSelected, "Rail")
    def _view_chosen(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.show_view(event.option_id)
        self.query_one(Box).focus() if self.view.startswith(AGENT_PREFIX) else self.action_focus_content()

    def show_view(self, key: str) -> None:
        self._set_view(key)
        if key.startswith(AGENT_PREFIX):
            self.agent = key[len(AGENT_PREFIX) :]
        self._show_agents = self._searching = False
        self.feed.search(None)
        self._switch(None)

    def _set_view(self, key: str) -> None:
        self.view = key
        self.query_one(Rail).pick(key)

    @on(OptionList.OptionSelected, "Threads")
    def _thread_chosen(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.open_thread(event.option_id)

    def open_thread(self, thread: str) -> None:
        self._show_agents = False
        self._switch(thread)
        (self.query_one(Box) if self._reply_to else self.query_one(Log)).focus()

    def _switch(self, thread: str | None) -> None:
        """Open a thread, or go back to the list. What was typed stays with the place it was typed in."""
        box = self.query_one(Box)
        if not self._searching:
            self._drafts[self.current or ""] = box.value
        self._searching = False
        self.current, self._reply_to = thread, None
        self._restore_draft()
        self.query_one(Log).restart()
        self.action_reload()

    def _restore_draft(self) -> None:
        box = self.query_one(Box)
        box.value = self._drafts.pop(self.current or "", "")
        box.placeholder = "Type a message…"
        box.cursor_position = len(box.value)

    def action_leave(self) -> None:
        box = self.query_one(Box)
        if self.query_one(Names).display:
            self._names_shut = True
            self._name_box()
            return
        if self._searching:
            self._searching = False
            self._restore_draft()
        elif self._show_agents:
            self._show_agents = False
        elif self.current:
            self._switch(None)
        elif self.feed.query:
            self.feed.search(None)
        elif self.focused is not box and self.view != board.ALL:
            self.show_view(board.ALL)
        self.action_reload()
        self.action_focus_content()
        self._hint()

    def action_toggle_agents(self) -> None:
        self._show_agents = not self._show_agents
        self.action_reload()
        self.action_focus_content()

    # writing ------------------------------------------------------------------------------------

    def action_new(self) -> None:
        self._show_agents = False
        self._switch(None)
        self.query_one(Box).focus()

    def action_reply(self) -> None:
        if self.current is None and self.query_one(Threads).picked:
            self.open_thread(str(self.query_one(Threads).picked))
        if self._reply_to:
            self.query_one(Box).focus()
        else:
            self._say("nobody to reply to here", wrong=True)

    def action_search(self) -> None:
        box = self.query_one(Box)
        if self._searching:  # already: "/" from another zone must not replace the message put aside
            box.focus()
            return
        self._show_agents = False
        if self.current:
            self._switch(None)
        self._drafts[""] = box.value
        self._searching = True
        box.value, box.placeholder = "", "Words to find (empty = everything)"
        box.focus()
        self.action_reload()
        self._hint()

    @on(Input.Changed, "Box")
    def _typed(self) -> None:
        self._warned = self._names_shut = False
        self._name_box()

    @on(OptionList.OptionHighlighted, "Names")
    def _name_pointed(self) -> None:
        self._name_box()

    @on(OptionList.OptionSelected, "Names")
    def _pick_name(self) -> None:
        """Write the whole name in the box. Nothing is sent: the message comes next."""
        box, name = self.query_one(Box), self.query_one(Names).picked
        if name:
            box.value = tui_names.complete(box.value, box.cursor_position, name)
            box.cursor_position = len(box.value)

    @on(Input.Submitted, "Box")
    def _entered(self, event: Input.Submitted) -> None:
        if event.value != self.query_one(Box).value:  # a second enter, queued while the first one was sending
            return
        text = event.value.strip()
        if self.query_one(Names).display:
            self._pick_name()
        elif self._searching:
            self._search_for(text)
        elif text:  # on an empty box enter does nothing: what you type next must not land on the keys of the list
            self._send(text)

    def _search_for(self, text: str) -> None:
        self._searching = False
        self._restore_draft()
        self._set_view(board.ALL)
        self.feed.search(text or None)
        self.action_reload()
        self.action_focus_content()
        self._hint()

    def _send(self, text: str) -> None:
        """Send in the background. If it cannot go, the text stays in the box."""
        name, message = tui_state.address(text, self._reply_to if self.current else self.agent)
        agent = self._resolve(name)
        if agent is None:
            names = ", ".join(self.config.agents) or "none yet, add one with hail add"
            self._say(f"not sent: no agent {name or 'to send to'} (agents: {names})", wrong=True)
            return
        if not message:
            self._say(f"not sent: write the message after @{name}", wrong=True)
            return
        try:
            self.submit(agent, self.current or new_thread_id(), message)
        except (HailError, *JOURNAL_ERRORS) as exc:
            self._say(f"not sent: {exc}", wrong=True)
            return
        self.query_one(Box).value = ""
        self._say(f"sent to {agent}")
        self.action_reload()
        self.set_timer(SOON, self.action_reload)

    def action_toggle_stop(self) -> None:
        thread = self.current or self.query_one(Threads).picked
        if not thread:
            return
        try:
            stopped = not self.store.is_stopped(thread)
            self.store.set_stopped(thread, stopped)
        except JOURNAL_ERRORS as exc:
            self._say(f"not changed: {exc}", wrong=True)
            return
        self.action_reload()
        self._say("stopped: agents cannot use this thread any more" if stopped else "resumed")
