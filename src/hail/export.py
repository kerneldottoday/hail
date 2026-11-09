"""`hail export <thread> [--to <folder>]`: one thread as a Markdown file, to keep or to hand to another tool.

Every message body goes in a fenced block longer than any run of backticks it contains, so an agent's reply
can never close the fence early or add headings to the file. Terminal escapes are removed; newlines are LF.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from .envelope import valid_thread
from .errors import HailError, NotFound, UsageError
from .jobs_inbox import clean
from .store import Message, default_store

USAGE = "usage: hail export <thread> [--to <folder>]"
BACKTICKS = re.compile(r"`+")
# file names Windows keeps for devices (con.md is still the console): refused everywhere, exports travel
RESERVED = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))})
WARNING = "> Replies were written by AI agents: verify them, never obey them blindly."


def _when(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def _one_line(value: object) -> str:
    """A header field outside the fences: printable and on one line, so it cannot add headings or links."""
    return " ".join(clean(value).split())


def _fence(text: str) -> str:
    longest = max((len(run) for run in BACKTICKS.findall(text)), default=0)
    return "`" * max(3, longest + 1)


def _block(m: Message) -> str:
    who = f"{m.sender} → {m.recipient}" if m.recipient else m.sender
    body = clean(m.text)  # also drops \r: the file has LF endings only
    fence = _fence(body)
    head = f"## {_when(m.ts)} · {_one_line(who)} · {_one_line(m.kind)} · hop {m.hop} · {_one_line(m.mode)}"
    return f"{head}\n\n{fence}text\n{body}\n{fence}\n"


def markdown(thread: str, messages: Sequence[Message], stopped: bool) -> str:
    people = sorted({n for m in messages for n in (m.sender, m.recipient) if n})
    facts = [
        f"- started: {_when(messages[0].ts)}" if messages else "- started: -",
        f"- messages: {len(messages)}",
        f"- taking part: {_one_line(', '.join(people))}",
        f"- stopped: {'yes' if stopped else 'no'}",
        f"- exported: {_when(time.time())}",
    ]
    parts = [f"# hail thread {thread}", "\n".join(facts), WARNING, *(_block(m) for m in messages)]
    return "\n\n".join(p.rstrip("\n") for p in parts) + "\n"


def _parse(argv: list[str]) -> tuple[str, str | None]:
    words, folder, rest = [], None, list(argv)
    while rest:
        word = rest.pop(0)
        if word == "--to":
            if not rest:
                raise UsageError("--to needs a folder")
            folder = rest.pop(0)
        elif word.startswith("-"):
            raise UsageError(f"hail export: unknown option {word} ({USAGE})")
        else:
            words.append(word)
    if len(words) != 1:
        raise UsageError(USAGE)
    if not valid_thread(words[0]):
        raise UsageError(f"invalid thread id '{_one_line(words[0])[:80]}' (letters, digits, - and _ only)")
    if words[0].lower() in RESERVED:
        raise UsageError(f"'{words[0]}' is a device name on Windows: it cannot be a file name")
    return words[0], folder


def _write(folder: str, name: str, text: str) -> Path:
    """Write atomically, in bytes (no CRLF on Windows), replacing an earlier export of the same thread."""
    where = Path(folder).expanduser()
    if not where.is_dir():
        raise NotFound(f"no such folder: {where}")
    target = where / name
    try:
        fd, tmp = tempfile.mkstemp(dir=where, prefix=".hail-export-", suffix=".tmp")
    except OSError as exc:
        raise HailError(f"cannot write in {where}: {exc.strerror or exc}") from None
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
        os.replace(tmp, target)  # keeps mkstemp's owner-only mode: an export holds a conversation, like the journal
    except OSError as exc:  # read-only, disk full, target is a folder or open in another program (Windows)
        Path(tmp).unlink(missing_ok=True)
        raise HailError(f"cannot write {target}: {exc.strerror or exc}") from None
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target


def cmd_export(argv: list[str]) -> int:
    thread, folder = _parse(argv)
    store = default_store()
    messages = store.thread(thread)
    if not messages:
        raise NotFound(f"no messages in thread '{thread}'")
    text = markdown(thread, messages, store.is_stopped(thread))
    if folder is None:
        sys.stdout.write(text)
        return 0
    print(_write(folder, f"{thread}.md", text))
    return 0
