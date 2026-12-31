"""CLI commands for agent-to-agent work: ask, send, status, council, log, threads, stop, telegram."""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from dataclasses import dataclass

from . import notice, render, tasks, watch
from .app import make_app
from .config import ConfigError
from .errors import EXIT, HailError, NotFound, UsageError
from .hub import CouncilResult, Outcome, Request
from .jobs_inbox import clean
from .store import Message, default_store
from .telegram import Telegram, TelegramError

VALUE_FLAGS = (
    "--thread",
    "--mode",
    "--skill",
    "--from",
    "--hop",
    "--agents",
    "--synth",
    "-n",
    "--grep",
    "--ref",
    "--expect",
)
BOOL_FLAGS = ("--json",)
HELP = ("-h", "--help")


@dataclass(frozen=True)
class Parsed:
    flags: dict[str, str]
    words: tuple[str, ...]


class HelpAsked(Exception):
    """``--help`` where a message was expected: nobody wants to send that to an agent."""


def parse(argv: list[str]) -> Parsed:
    """Leading --flags, then the message words (``--json`` is accepted anywhere)."""
    flags: dict[str, str] = {}
    rest = list(argv)
    while rest and rest[0] in (*VALUE_FLAGS, *BOOL_FLAGS):
        flag = rest.pop(0)
        if flag in BOOL_FLAGS:
            flags[flag] = "1"
            continue
        if not rest:
            raise UsageError(f"{flag} needs a value")
        flags[flag] = rest.pop(0)
    words = [w for w in rest if w not in BOOL_FLAGS]
    if len(words) == 1 and words[0] in HELP:
        raise HelpAsked
    if len(words) != len(rest):
        flags["--json"] = "1"
    return Parsed(flags, tuple(words))


def _request(agent: str | None, parsed: Parsed) -> Request:
    message = " ".join(parsed.words) if parsed.words else _read_stdin()
    return Request(
        message=message,
        agent=agent,
        skill=parsed.flags.get("--skill"),
        thread=parsed.flags.get("--thread"),
        mode=parsed.flags.get("--mode"),
        sender=parsed.flags.get("--from"),
        hop=_int(parsed.flags["--hop"]) if "--hop" in parsed.flags else None,
        expect=parsed.flags.get("--expect"),
    )


def cmd_ask(agent: str | None, argv: list[str]) -> int:
    parsed = parse(argv)
    app = make_app()
    out = app.hub.consult(_request(agent, parsed))
    footer = clean(out.footer)
    if "--json" in parsed.flags:
        row = {"agent": out.agent, "reply": out.text, "ok": out.ok, "thread": out.thread, "hop": out.hop}
        row.update(problem=out.problem, check_output=out.check_output, file=out.file, file_problem=out.file_problem)
        print(render.dumps(render.compact({**row, "footer": footer})))
    else:
        print(out.text, flush=True)  # before what hail says about it, also when both go to one pipe
        if footer:
            print(footer, file=sys.stderr)  # the agent's status line: for you, not part of the reply
        print(f"hail: thread {out.thread} · hop {out.hop}", file=sys.stderr)
        if out.file:
            print(f"hail: the file is here: {out.file}", file=sys.stderr)
        elif out.file_problem:
            where = app.config.agents[out.agent].host
            print(
                f"hail: the file is still on {where}, it could not be copied here: {out.file_problem}", file=sys.stderr
            )
    if not out.ok:
        print(f"hail: {out.report or repr(out.agent) + ' exited with an error'}", file=sys.stderr)
    if out.unsure:
        return EXIT["temporary"]
    return EXIT["ok"] if out.ok else EXIT["agent_error"]


def cmd_ask_skill(argv: list[str]) -> int:
    """``hail ask --skill X msg`` or ``hail ask <agent> msg``."""
    if argv and not argv[0].startswith("-"):
        return cmd_ask(argv[0], argv[1:])
    return cmd_ask(None, argv)


def cmd_send(argv: list[str]) -> int:
    agent = argv[0] if argv and not argv[0].startswith("-") else None
    parsed = parse(argv[1:] if agent else argv)
    if agent is None and "--skill" not in parsed.flags:  # said now, not by a task that fails a moment later
        raise UsageError('name an agent (hail send <agent> "msg") or a --skill')
    app = make_app()
    if agent is not None:
        app.hub.named(agent)
    req = _request(agent, parsed)
    ref = parsed.flags.get("--ref")
    sub = tasks.submit(app.store, req, app.hub.thread_for(req.thread), app.hub.sender_for(req.sender), ref=ref)
    task = app.store.get_task(sub.id) if sub.reused else None
    if not sub.reused:
        notice.register(app.store, sub.id, os.environ)
    status = task.status if task else "submitted"
    if "--json" in parsed.flags:
        row = {"id": sub.id, "thread": sub.thread, "status": status, "ref": sub.ref, "reused": sub.reused}
        print(render.dumps(render.compact(row)))
    else:
        again = f" - ref {ref} already sent, {status}" if sub.reused else ""
        print(f"{sub.id} (thread {sub.thread}){again} - check with: hail status {sub.id}")
    return 0


def cmd_status(argv: list[str]) -> int:
    parsed = parse(argv)
    argv = list(parsed.words)
    if len(argv) != 1:
        raise UsageError("usage: hail status <task-id>")
    store = default_store()
    task = tasks.status(store, argv[0])
    if task is None:
        raise NotFound(f"unknown task '{argv[0]}'")
    notice.opened(store, task, os.environ)
    if "--json" in parsed.flags:
        print(render.dumps(render.compact({**render.task_row(task), "file": tasks.copy_of(task)})))
    else:
        print(tasks.describe(task))
    return {"failed": EXIT["agent_error"], "uncertain": EXIT["temporary"]}.get(task.status, 0)


def cmd_task(argv: list[str]) -> int:
    if len(argv) != 1:
        raise UsageError("usage: hail _task <task-id>")
    app = make_app()
    tasks.run(app.hub, app.store, argv[0])
    return 0


def cmd_hook(_argv: list[str]) -> int:
    """Run by the Claude Code plugin. Only a real notice may exit 2: any other trouble stays silent for Claude."""
    try:
        return notice.hook(default_store(), sys.stdin.read(), os.environ)
    except Exception as exc:
        print(f"hail: {exc}", file=sys.stderr)
        return EXIT["error"]


def cmd_watch(_argv: list[str]) -> int:
    """Run by the Claude Code plugin when a session starts. As for ``_hook``, only a real notice may exit 2."""
    try:
        return watch.hook(default_store(), sys.stdin.read(), os.environ)
    except Exception as exc:
        print(f"hail: {exc}", file=sys.stderr)
        return EXIT["error"]


def cmd_council(argv: list[str]) -> int:
    parsed = parse(argv)
    names = [n.strip() for n in parsed.flags.get("--agents", "").split(",") if n.strip()]
    question = " ".join(parsed.words) if parsed.words else _read_stdin()
    result = make_app().hub.council(
        question, names, synth=parsed.flags.get("--synth"), thread=parsed.flags.get("--thread")
    )
    if "--json" in parsed.flags:
        print(render.dumps(_council_row(result)))
    else:
        _print_council(result)
    print(f"hail: thread {result.thread}", file=sys.stderr)
    return _council_exit(result)


def _council_exit(result: CouncilResult) -> int:
    """0 if one agent answered; else the shared hail exit code (e.g. 5 when no agent exists), or 4."""
    if any(a.ok for a in result.answers):
        return EXIT["ok"]
    codes = {a.exit_code or EXIT["agent_error"] for a in result.answers}
    return codes.pop() if len(codes) == 1 else EXIT["agent_error"]


def _outcome_row(out: Outcome) -> dict[str, object]:
    row = {"agent": out.agent, "reply": out.text, "ok": out.ok, "hop": out.hop, "footer": clean(out.footer)}
    return render.compact(row)


def _council_row(result: CouncilResult) -> dict[str, object]:
    return render.compact(
        {
            "thread": result.thread,
            "answers": [_outcome_row(a) for a in result.answers],
            "synthesis": _outcome_row(result.synthesis) if result.synthesis else None,
        }
    )


def _print_council(result: CouncilResult) -> None:
    for answer in result.answers:
        print(f"== {answer.agent}{'' if answer.ok else ' (failed)'}\n{answer.text}\n")
        if answer.footer:
            print(f"[{answer.agent}] {clean(answer.footer)}", file=sys.stderr)
    if result.synthesis:
        print(f"== synthesis by {result.synthesis.agent}\n{result.synthesis.text}")


def cmd_log(argv: list[str]) -> int:
    parsed = parse(argv)
    limit = _int(parsed.flags.get("-n", "20"))
    messages = default_store().recent(limit, grep=parsed.flags.get("--grep"))
    if "--json" in parsed.flags:
        render.print_lines(render.message_row(m) for m in messages)  # already oldest first
        return 0
    for msg in messages:
        print(_line(msg))
    return 0


def cmd_threads(argv: list[str]) -> int:
    parsed = parse(argv)
    threads = default_store().threads(_int(parsed.flags.get("-n", "10")))
    if "--json" in parsed.flags:
        render.print_lines(render.thread_row(t) for t in threads)
        return 0
    for t in threads:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(t.last))
        print(f"{t.thread:<14} {when}  {t.count:>3} messages{'  STOPPED' if t.stopped else ''}")
    return 0


def cmd_thread(argv: list[str]) -> int:
    parsed = parse(argv)
    argv = list(parsed.words)
    if len(argv) != 1:
        raise UsageError("usage: hail thread <thread-id>")
    messages = default_store().thread(argv[0])
    if not messages:
        raise NotFound(f"no messages in thread '{argv[0]}'")
    if "--json" in parsed.flags:
        render.print_lines(render.message_row(m) for m in messages)
        return 0
    for msg in messages:
        print(_line(msg, full=True))
    return 0


def cmd_stop(argv: list[str], stopped: bool = True) -> int:
    if len(argv) != 1:
        raise UsageError(f"usage: hail {'stop' if stopped else 'resume'} <thread-id>")
    default_store().set_stopped(argv[0], stopped)
    print(f"thread {argv[0]} {'stopped' if stopped else 'resumed'}")
    return 0


def cmd_telegram(argv: list[str]) -> int:
    action = argv[0] if argv else ""
    app = make_app()
    if app.telegram is None:
        raise ConfigError("telegram is not configured: add [telegram] chat_id and a token_file (see README)")
    try:
        if action == "test":
            app.telegram.send("✅ hail is connected to this chat.")
            print("test message sent")
            return 0
        if action == "watch":
            return _watch(app.telegram)
    except TelegramError as exc:
        raise HailError(f"telegram: {exc}") from None
    raise UsageError("usage: hail telegram test|watch")


def _watch(tg: Telegram) -> int:
    print("watching Telegram (Ctrl+C to stop)", file=sys.stderr)
    delay = 1
    while True:
        try:
            tg.poll_once()
            delay = 1
        except KeyboardInterrupt:
            return 0
        except Exception as exc:  # keep the watcher alive (network, database, ...)
            print(f"hail: telegram: {exc} (retry in {delay}s)", file=sys.stderr)
            time.sleep(delay)
            delay = min(delay * 2, 60)


def _line(msg: Message, full: bool = False) -> str:
    when = time.strftime("%m-%d %H:%M:%S", time.localtime(msg.ts))
    arrow = f"{msg.sender} → {msg.recipient}" if msg.recipient else msg.sender
    text = msg.text if full else msg.text.replace("\n", " ")[:140]
    return f"{when} {msg.thread} h{msg.hop} {msg.kind:<7} {arrow}: {text}"


def _int(value: str) -> int:
    if not value.isdigit() or int(value) <= 0:
        raise UsageError(f"expected a positive number, got '{value}'")
    return int(value)


def _read_stdin() -> str:
    if sys.stdin is None or sys.stdin.isatty():
        raise UsageError("no message (pass it as an argument or on stdin)")
    return sys.stdin.read()


TUI_MISSING = "hail tui needs Textual: uv tool install 'hail-agent[tui]' (or pip install 'hail-agent[tui]')"


def cmd_tui(argv: list[str]) -> int:
    if argv:
        raise UsageError("usage: hail tui")
    if importlib.util.find_spec("textual") is None:
        raise HailError(TUI_MISSING)
    from .doctor import check  # is the program there: never sends a message, costs nothing
    from .tui import HailBoard

    app = make_app()

    def submit(agent: str, thread: str, message: str) -> str:
        req = Request(message=message, agent=agent, thread=thread)
        return tasks.submit(app.store, req, app.hub.thread_for(thread), app.hub.sender_for(None)).id

    HailBoard(app.store, app.config, submit, probe=check).run()
    return 0
