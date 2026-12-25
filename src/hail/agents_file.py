"""Change the agents file without ever leaving it broken.

The new text is read back in full before it replaces the old one, so a file hail could read stays a file hail can
read. Comments and layout are kept: tables are added at the end or cut out, nothing is rewritten.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .config import ConfigError, build_config, config_path, parse_agent, parse_text
from .errors import HailError, NotFound

BACKUP = ".bak"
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


def add(name: str, raw: Mapping[str, Any], template: str) -> Path:
    """Add one agent at the end of the file, created from ``template`` if needed."""
    parse_agent(name, dict(raw))  # the clearest message about the agent itself
    path = config_path()
    text = _text(path) if path.exists() else template
    if name in parse_text(text, path).get("agents", {}):
        raise ConfigError(f"agent '{name}' already exists in {path}")
    _replace(path, text + to_toml(name, raw))
    return path


def remove(name: str) -> Path:
    """Cut one agent out, with its checks. The file as it was is kept next to it (.bak)."""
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
                kept += _heading(cut)
            inside = bool(own.match(line))
            cut = []
        (cut if inside else kept).append(line)
    return "".join(kept)


def _heading(cut: list[str]) -> list[str]:
    """The comment lines just above the next table: they are about that table, not about the one cut out."""
    at = len(cut)
    while at and cut[at - 1].lstrip().startswith("#"):
        at -= 1
    return cut[at:]


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from None


def _replace(path: Path, text: str) -> None:
    build_config(parse_text(text, path), path)  # names, aliases and rules together: refused before anything is written
    _write(path, text)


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
        os.replace(tmp, target)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise HailError(f"cannot write {target}: {exc.strerror or exc}") from None
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
