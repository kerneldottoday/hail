"""Change the agents file without ever leaving it broken.

The new text is read back in full before it replaces the old one, so a file hail could read stays a file hail can
read. Comments and layout are kept: tables are added at the end or cut out, nothing is rewritten.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import liveness
from .config import ConfigError, build_config, config_path, parse_agent, parse_text
from .errors import HailError, NotFound
from .store import hail_home

BACKUP = ".bak"
PATIENCE = 10.0  # seconds to wait for another change to end
HEADER = re.compile(r"^\s*\[")  # a table header, once multi-line values are ruled out (see _without)


def to_toml(name: str, raw: Mapping[str, Any]) -> str:
    lines = [f"\n[agents.{name}]"]
    lines += [f"{key} = {_value(value)}" for key, value in raw.items()]
    return "\n".join(lines) + "\n"


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def create(template: str) -> bool:
    """Write the commented template; False when there is a file already."""
    path = config_path()
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(template, encoding="utf-8")
    return True


@contextmanager
def _alone() -> Iterator[None]:
    """Two changes at once (two clicks, or `hail add` next to the page) would each write without the other's."""
    with liveness.turn(hail_home() / "agents.lock", PATIENCE) as mine:
        if not mine:
            raise HailError("another hail is changing the agents file: try again")
        yield


def add(name: str, raw: Mapping[str, Any], template: str) -> Path:
    """Add one agent at the end of the file, created from ``template`` if needed."""
    parse_agent(name, dict(raw))  # the clearest message about the agent itself
    path = config_path()
    with _alone():
        text = _text(path) if path.exists() else template
        if name in parse_text(text, path).get("agents", {}):
            raise ConfigError(f"agent '{name}' already exists in {path}")
        added = to_toml(name, raw)
        _replace(path, text + (added.replace("\n", "\r\n") if "\r\n" in text else added))
    return path


def remove(name: str) -> Path:
    """Cut one agent out, with its checks. The file as it was is kept next to it (.bak)."""
    with _alone():
        return _remove(name)


def _remove(name: str) -> Path:
    path = config_path()
    if not path.exists():
        raise NotFound(f"no agents file at {path}")
    text = _text(path)
    before = parse_text(text, path)
    agents = before.get("agents", {})
    if name not in agents:
        raise NotFound(f"unknown agent '{name}'")
    wanted = {**before, "agents": {k: v for k, v in agents.items() if k != name}}
    left = _without(text, name)
    try:
        clean = {"agents": {}, **parse_text(left, path)} == wanted
    except ConfigError:
        clean = False
    if not clean:  # written in a way hail does not take apart
        raise HailError(f"'{name}' is written in a way hail cannot cut out safely: remove it by hand in {path}")
    _write(path.with_name(path.name + BACKUP), text)
    _replace(path, left)
    return path


def _without(text: str, name: str) -> str:
    """``text`` without [agents.<name>] and its sub-tables. The caller checks what is left means the same."""
    quoted = re.escape(name)
    own = re.compile(rf"""^\s*\[\s*agents\s*\.\s*(?:{quoted}|"{quoted}"|'{quoted}')\s*[.\]]""")
    kept: list[str] = []
    cut: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if HEADER.match(line):
            if inside and not own.match(line):
                kept += _not_its_own(cut)
            inside = bool(own.match(line))
            cut = []
        (cut if inside else kept).append(line)
    return "".join(kept + (_not_its_own(cut) if inside else []))


def _not_its_own(cut: list[str]) -> list[str]:
    """Comments after the last setting: from the first empty line on, or just above the next table, they are not
    about the agent cut out (notes, other agents put aside)."""
    at = len(cut)
    while at and (not cut[at - 1].strip() or cut[at - 1].lstrip().startswith("#")):
        at -= 1
    left = cut[at:]
    empty = next((i for i, line in enumerate(left) if not line.strip()), 0)
    return left[empty:] if any(line.strip() for line in left[empty:]) else []


def _text(path: Path) -> str:
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:  # its line endings are kept as they are
            return fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from None


def _replace(path: Path, text: str) -> None:
    build_config(parse_text(text, path), path)  # names, aliases and rules together: refused before anything is written
    _write(path, text)


def _swap(tmp: str, target: Path) -> None:
    """Windows refuses while somebody reads the file, which never takes long."""
    for wait in (0.02, 0.05, 0.1, 0.3, 0.5):
        try:
            return os.replace(tmp, target)
        except PermissionError:
            time.sleep(wait)
    os.replace(tmp, target)


def _write(path: Path, text: str) -> None:
    """All or nothing. A link (dotfiles kept elsewhere) stays a link."""
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o600
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".hail-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        _swap(tmp, target)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise HailError(f"cannot write {target}: {exc.strerror or exc}") from None
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
