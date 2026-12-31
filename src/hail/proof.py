"""--expect <file>: hail looks for the file an agent was asked to write, instead of taking its word for it."""

from __future__ import annotations

import os
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Agent
from .errors import UsageError
from .runner import RETRY_PAUSE, SSH_FAILED, remote_quote, ssh_run

SLACK = 5  # seconds: file times are whole seconds on some systems
WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")


@dataclass(frozen=True)
class Verdict:
    problem: str = ""  # empty: the file is there, has content and is from this request
    unsure: bool = False  # the check itself could not run
    output: str = ""  # what the user's checks printed: untrusted, secrets masked


def validate(agent: Agent, path: str, mode: str) -> None:
    """Refuse, before anything is sent, a file hail could not check."""
    if not path.strip() or len(path) > 500 or any(ord(c) < 32 for c in path):
        raise UsageError("--expect needs the path of one file")
    if mode != "action":
        raise UsageError("--expect needs --mode action: in advice mode an agent must not write files")
    if not agent.is_remote:
        return
    if agent.forced_command:
        raise UsageError(f"--expect cannot check '{agent.name}': its server only runs its own command (forced_command)")
    if WINDOWS_PATH.match(path):
        raise UsageError(
            f"--expect got '{path}', a Windows path, but '{agent.name}' runs on {agent.host}. Git Bash rewrites "
            "paths that start with / or an unquoted ~: write '~/folder/file', in quotes"
        )
    if not path.startswith(("/", "~/")):
        raise UsageError(f"--expect needs a full path on {agent.host} (/... or '~/...'), got '{path}'")


def instruction(path: str) -> str:
    return f"\n\n[hail] Write the result to this file: {path}\nhail checks that it exists once you have answered."


PROMISE = re.compile(
    re.escape(instruction("\0")).replace(re.escape("\0"), r"(?P<path>[^\n]*)") + r"\s*\Z"
)  # what --expect adds under a message


def split(text: str) -> tuple[str, str]:
    """A request as it was written, and the file it asked for ('' when there is none)."""
    promise = PROMISE.search(text)
    return (text[: promise.start()], promise["path"]) if promise else (text, "")


def check(agent: Agent, path: str, started: float, ended: float | None = None) -> Verdict:
    """``started``: time.time() just before the agent was called; ``ended``: when that job was over, if it was."""
    state = _remote(agent, path) if agent.is_remote else _local(path)
    if state.startswith("age "):
        written = time.time() - int(state[4:])
        if written < started - SLACK:
            return Verdict(f"the agent answered, but {path} was not touched: it is an older file")
        if ended is not None and written > ended + SLACK:
            return Verdict(f"the agent answered, but {path} has changed since: it is not what this job wrote any more")
        return Verdict()
    if state in ("missing", "empty", "not a file"):
        return Verdict(f"the agent answered, but {path} is {state}")
    return Verdict(f"the agent answered, but hail could not check {path}: {state}", unsure=True)


def _local(path: str) -> str:
    file = Path(os.path.expanduser(path))
    try:
        info = file.stat()
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except OSError as exc:
        return str(exc)
    if not file.is_file():
        return "not a file"
    # a copied or moved file keeps its old mtime; its ctime (creation time on Windows) says when it landed here
    return f"age {int(time.time() - max(info.st_mtime, info.st_ctime))}" if info.st_size else "empty"


def _remote(agent: Agent, path: str) -> str:
    script = (
        f"f={remote_quote(path)}; "
        '[ -e "$f" ] || { echo missing; exit 0; }; [ -f "$f" ] || { echo not a file; exit 0; }; '
        '[ -s "$f" ] || { echo empty; exit 0; }; '
        # the age is worked out on the server: its clock may differ from ours
        'c=$(stat -c %Z "$f" 2>/dev/null || stat -f %c "$f") && echo "age $(( $(date +%s) - c ))"'
    )
    proc, error = ssh_run(agent.host or "", "sh -c " + shlex.quote(script))
    if proc is None or proc.returncode == SSH_FAILED:  # reading twice is harmless
        time.sleep(RETRY_PAUSE)
        proc, error = ssh_run(agent.host or "", "sh -c " + shlex.quote(script))
    if proc is None:
        return error
    lines = proc.stdout.decode("utf-8", "replace").strip().splitlines()  # a login banner may come first
    last = lines[-1] if lines else ""
    if last in ("missing", "empty", "not a file") or re.fullmatch(r"age -?\d+", last):
        return last
    return proc.stderr.decode("utf-8", "replace").strip()[-200:] or f"unexpected answer (exit {proc.returncode})"
