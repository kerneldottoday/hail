"""The file an agent was asked to write, brought back: a copy on this computer, for you and for Claude to open.

One copy per job and per path, in ``~/.hail/files/<thread>/<mark of the path>/``. A copy that does not work never fails
the job: the file is still where the agent wrote it.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import secrets
import shlex
from dataclasses import dataclass
from pathlib import Path

from .config import Agent
from .envelope import valid_thread
from .runner import remote_quote, ssh_run
from .store import hail_home

LIMIT = 20 * 1024 * 1024  # bytes
SECONDS = 180  # for the copy: a slow line, a big file
TOO_BIG = 4  # exit code of the script below
NAME_MAX = 120
SLACK = 5.0  # seconds: file times are whole seconds on some systems
UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
RESERVED = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[0-9]|lpt[0-9])(\.|$)", re.I)  # devices, for Windows


@dataclass(frozen=True)
class Copy:
    path: Path | None = None
    problem: str = ""


def bring(agent: Agent, path: str, thread: str) -> Copy:
    """Copy ``path`` from the agent's machine. An agent on this computer needs no copy."""
    if agent.host is None:
        return Copy()
    raw, problem = _read(agent.host, path)
    if raw is None:
        return Copy(problem=problem)
    try:
        return Copy(_write(place(thread, path), raw))
    except OSError as exc:
        return Copy(problem=f"it could not be written here: {exc}")


def found(thread: str, path: str, since: float, until: float = math.inf) -> Path | None:
    """The copy made between these two times: an older or a newer one is the result of another request."""
    if not valid_thread(thread):
        return None
    copy = place(thread, path)
    try:
        return copy if copy.is_file() and since - SLACK <= copy.stat().st_mtime <= until + SLACK else None
    except OSError:
        return None


def safe_name(path: str) -> str:
    """The name of the file, without anything that means something else on one system or another."""
    name = UNSAFE.sub("_", path.strip().rstrip("/").split("/")[-1]).rstrip(". ")
    if not name:
        return "file"
    stem, ending = os.path.splitext(name)
    ending = ending[:20]
    name = stem[: NAME_MAX - len(ending)] + ending
    return f"_{name}" if RESERVED.match(name) else name


def place(thread: str, path: str) -> Path:
    """Two files of one job may have the same name in different folders."""
    return hail_home() / "files" / thread / hashlib.sha256(path.encode()).hexdigest()[:6] / safe_name(path)


def _read(host: str, path: str) -> tuple[bytes | None, str]:
    mark = f"hail-{secrets.token_hex(8)}"  # a login banner may come before the file
    script = (
        f'f={remote_quote(path)}; s=$(wc -c <"$f") || exit 3; s=$((s)); '
        f'[ "$s" -le {LIMIT} ] || {{ echo "$s bytes" >&2; exit {TOO_BIG}; }}; '
        f'printf \'\\n%s %s\\n\' {mark} "$s"; head -c "$s" "$f"'
    )
    proc, error = ssh_run(host, "sh -c " + shlex.quote(script), seconds=SECONDS)
    if proc is None:
        return None, error
    if proc.returncode == TOO_BIG:
        return None, f"it is too big (more than {LIMIT // 1024 // 1024} MB)"
    if proc.returncode != 0:
        why = proc.stderr.decode("utf-8", "replace").strip()[-200:]
        return None, why or f"it could not be read (exit {proc.returncode})"
    _, _, rest = proc.stdout.partition(f"\n{mark} ".encode())
    size, _, body = rest.partition(b"\n")
    if not size.isdigit() or int(size) != len(body):
        return None, "the copy is not complete"
    return body, ""


def _write(copy: Path, raw: bytes) -> Path:
    """All or nothing, and for you alone: the server may have kept this file private."""
    for folder in (copy.parents[2], copy.parents[1], copy.parent):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = copy.with_name(f".{secrets.token_hex(6)}.part")
    try:
        with os.fdopen(
            os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600), "wb"
        ) as fh:
            fh.write(raw)
        os.replace(tmp, copy)
    finally:
        tmp.unlink(missing_ok=True)
    return copy
