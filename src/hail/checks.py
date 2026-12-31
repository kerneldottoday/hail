"""Run the user's checks (see rules.py) once the agent has answered, and believe their exit code, not the agent.

They run where the agent works, as the same user: if one executes code the agent wrote (a test suite), the agent
gains nothing it did not have.
"""

from __future__ import annotations

import math
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from typing import IO, Any

from .config import Agent
from .jobs_inbox import clean
from .proof import Verdict
from .redact import redact
from .rules import Check, for_job, matching
from .runner import (
    KILL_GRACE,
    RETRY_PAUSE,
    SSH_FAILED,
    SSH_OPTIONS,
    decode,
    local_env,
    remote_quote,
    remote_setup,
    ssh_never_opened,
)

OUTPUT_CHARS = 1500  # the end of the output, where test runners say what failed (shared between failing checks)
TAIL_BYTES = 64 * 1024  # kept while it runs: secrets are masked in all of it, then it is cut
DRAIN = 2.0  # seconds to read what is left, when something the check started still holds its output
SSH_MARGIN = 30  # seconds for connecting, on top of the limit the server applies
TIMED_OUT = (124, 137)  # exit codes of timeout(1): stopped, killed
NOT_RUN = (126, 127)  # a POSIX shell: not executable, not found
FILE_VAR = "HAIL_FILE"  # the --expect file, for the command


def run(agent: Agent, path: str | None, drop_env: Sequence[str] = ()) -> Verdict:
    """Run every check that applies to a request that promised ``path``; check_timeout is for all of them together.

    ``drop_env`` names variables (secrets) the commands must not inherit.
    """
    windows = sys.platform == "win32" and not agent.is_remote
    return _all(agent, matching(agent.checks, path, windows), path, drop_env, "the agent answered, but ")


def run_for_job(agent: Agent, job: str, path: str, drop_env: Sequence[str] = ()) -> Verdict:
    """The checks for a job the agent runs on its own, on the report it wrote."""
    return _all(agent, for_job(agent.checks, job), path, drop_env, "")


def _all(agent: Agent, checks: Sequence[Check], path: str | None, drop_env: Sequence[str], intro: str) -> Verdict:
    deadline = time.monotonic() + agent.check_timeout
    found = []
    for check in checks:
        verdict = _one(agent, check, path, deadline - time.monotonic(), drop_env)
        if verdict.problem:
            found.append((check.name, verdict))
    if not found:
        return Verdict()
    share = OUTPUT_CHARS // len(found)
    return Verdict(
        intro + "; ".join(v.problem for _, v in found),
        unsure=all(v.unsure for _, v in found),  # one real failure is enough to know
        output="\n".join(f"{name}: {v.output[-share:]}" for name, v in found if v.output),
    )


def _one(agent: Agent, check: Check, path: str | None, left: float, drop_env: Sequence[str]) -> Verdict:
    label, limit = f"the check '{check.name}'", math.ceil(round(left, 3))  # rounded: 120.00000000000001 is 120
    if limit < 1:
        return Verdict(f"{label} was not run: check_timeout ({agent.check_timeout}s) was used up", unsure=True)
    if agent.host is None:
        extra = {FILE_VAR: os.path.abspath(os.path.expanduser(path))} if path else {}
        code, raw, elapsed = _execute(check.run, limit, local_env(agent, extra, (*drop_env, FILE_VAR)))
    else:
        argv = ("ssh", *SSH_OPTIONS, "--", agent.host, "sh -c " + shlex.quote(_remote(agent, check, path, limit)))
        code, raw, elapsed = _execute(argv, limit + KILL_GRACE + SSH_MARGIN)
        if code == SSH_FAILED and ssh_never_opened(raw.decode("utf-8", "replace"), elapsed):
            time.sleep(RETRY_PAUSE)  # once, and only when the check cannot have started
            code, raw, elapsed = _execute(argv, limit + KILL_GRACE + SSH_MARGIN)
    if code == 0:
        return Verdict()
    output = readable(raw, local=not agent.is_remote)
    if code is None or (agent.is_remote and code in TIMED_OUT and elapsed >= limit):
        return Verdict(f"{label} did not finish within {limit}s", unsure=True, output=output)
    if agent.is_remote and code == SSH_FAILED:
        return Verdict(f"{label} lost the connection to {agent.host}", unsure=True, output=output)
    if code in NOT_RUN:
        return Verdict(f"{label} could not run (exit {code})", unsure=True, output=output)
    return Verdict(f"{label} failed (exit {code})", output=output)


def readable(raw: bytes, local: bool = False) -> str:
    """The end of the output: no terminal codes (they could split a secret), secrets masked, and only then cut."""
    return redact(clean(decode(raw, local))).strip()[-OUTPUT_CHARS:]


def _remote(agent: Agent, check: Check, path: str | None, limit: int) -> str:
    file = f"export {FILE_VAR}={remote_quote(path)}; " if path else f"unset {FILE_VAR}; "
    # 255 is how ssh says it lost the connection: a check that exits 255 itself comes back as 254
    own = '; s=$?; [ "$s" -ne 255 ] || s=254; exit "$s"'
    return f'{file}{remote_setup(agent, limit)}"$@" sh -c {shlex.quote(check.run)} 2>&1 </dev/null{own}'


def _execute(
    command: str | Sequence[str], seconds: float, env: Mapping[str, str] | None = None
) -> tuple[int | None, bytes, float]:
    """Exit code (None: stopped after ``seconds``), the end of the output, and how long it took.

    A string goes to the shell. Not subprocess.run: on a timeout it kills the shell only, then waits for the
    programs the shell started.
    """
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            command,
            shell=isinstance(command, str),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            **_own_group(),
        )
    except OSError as exc:
        return NOT_RUN[0], str(exc).encode(), 0.0
    tail = bytearray()
    reader = threading.Thread(target=_keep_tail, args=(proc.stdout, tail), daemon=True)
    reader.start()
    code: int | None
    try:
        code = proc.wait(seconds)
    except subprocess.TimeoutExpired:
        code = None
        _kill_tree(proc)
    except BaseException:  # hail is being stopped: the check is in its own group and would go on alone
        _kill_tree(proc)
        raise
    elapsed = time.monotonic() - started
    reader.join(DRAIN)
    return code, bytes(tail), elapsed


def _keep_tail(stream: IO[bytes], tail: bytearray) -> None:
    while chunk := os.read(stream.fileno(), 8192):
        tail += chunk
        del tail[:-TAIL_BYTES]


def _own_group() -> dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    try:
        _kill_group(proc)
    except OSError:
        pass  # the agent has answered: a check that will not die must not lose that
    proc.kill()
    proc.wait()


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        os.killpg(proc.pid, signal.SIGKILL)  # not reaped yet, so the group still exists
