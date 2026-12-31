"""[agents.<name>.checks]: commands the user writes once, and that hail then runs after every matching task.

A found mistake becomes a check, and later runs cannot repeat it unseen. Only the agents file can add, change or skip
one: no option and no MCP argument names them.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
KEYS = frozenset({"run", "file", "job"})
MAX_CHECKS = 32
MAX_COMMAND = 2000
MAX_PATTERN = 200


@dataclass(frozen=True)
class Check:
    name: str
    run: str
    file: str | None = None  # a pattern for the name of the --expect file; None: every action request
    job: str | None = None  # a pattern for the name of a job the agent runs on its own: never after a request


def parse_checks(table: Any) -> tuple[Check, ...]:
    if not isinstance(table, dict) or len(table) > MAX_CHECKS:
        raise ValueError(f"'checks' must be a table of at most {MAX_CHECKS} checks")
    return tuple(_parse(name, raw) for name, raw in table.items())


def _parse(name: str, raw: Any) -> Check:
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"invalid check name '{name}' (lowercase, digits, - or _)")
    fields = {"run": raw} if isinstance(raw, str) else raw
    if not isinstance(fields, dict) or not set(fields) <= KEYS:
        raise ValueError(f"check '{name}' must be 'command' or {{ file = \"name*.md\", run = 'command' }}")
    run = fields.get("run")
    if not isinstance(run, str) or not run.strip() or len(run) > MAX_COMMAND:
        raise ValueError(f"check '{name}': 'run' must be a command (1-{MAX_COMMAND} characters)")
    if any(ord(c) < 32 and c != "\t" for c in run):  # cmd.exe would run the first line only, and call it a pass
        raise ValueError(f"check '{name}' must be one line: put a longer one in a script")
    if "file" in fields and "job" in fields:
        raise ValueError(f"check '{name}' is for a 'file' or for a 'job', not both")
    file = _pattern(name, fields["file"]) if "file" in fields else None
    return Check(name, run, file, _job_pattern(name, fields["job"]) if "job" in fields else None)


def _pattern(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_PATTERN or re.search(r"[\\/]", value):
        raise ValueError(f"check '{name}': 'file' must match the name of a file, without its folder (\"report*.md\")")
    return value


def _job_pattern(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_PATTERN:
        raise ValueError(f"check '{name}': 'job' must match the name of a scheduled job (\"Weekly*\")")
    return value


def for_job(checks: Sequence[Check], job: str) -> tuple[Check, ...]:
    """The checks for the report of a job the agent runs on its own."""
    return tuple(c for c in checks if c.job is not None and fnmatchcase(job.lower(), c.job.lower()))


def matching(checks: Sequence[Check], path: str | None, windows: bool = False) -> tuple[Check, ...]:
    """The checks of a request that promised ``path``.

    Only the file's name counts: ~/x/r.md, /home/me/x/r.md and ~/y/../x/r.md are the same file, and another spelling
    of its folder must not be a way around a check. A link with another name is another file here.
    """
    name = re.split(r"[\\/]" if windows else "/", path)[-1].lower() if path else None
    if windows and name:
        name = name.rstrip(". ")  # Windows ignores them: "r.md." opens r.md
    asked = (c for c in checks if c.job is None)
    return tuple(c for c in asked if c.file is None or (name is not None and fnmatchcase(name, c.file.lower())))
