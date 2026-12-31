"""Load and validate the agents file (TOML)."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised only on 3.10
    import tomli as tomllib

from . import parsers
from .policy import Policy, PolicyError, parse_policy
from .presets import HERMES_READ_ONLY_TOOLSETS, get_preset
from .rules import Check, parse_checks

DEFAULT_TIMEOUT = 180
DEFAULT_TASK_TIMEOUT = 1800  # background tasks (hail send) may take longer than someone waiting for an answer
MAX_TASK_TIMEOUT = 5 * 3600  # below tasks.STALE_AFTER: a running task is never mistaken for a dead one
DEFAULT_MAX_CHARS = 8000
RESERVED_NAMES = frozenset(
    {
        "list",
        "init",
        "add",
        "doctor",
        "mcp",
        "help",
        "version",
        "ask",
        "send",
        "status",
        "council",
        "log",
        "thread",
        "threads",
        "stop",
        "resume",
        "telegram",
        "jobs",
        "inbox",
        "prune",
        "tui",
        "open",
    }
)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
HOST_RE = re.compile(r"^[A-Za-z0-9_.@:\[\]-]+$")
LOCAL_HOSTS = frozenset({"", "local", "localhost"})
KNOWN_KEYS = frozenset(
    {
        "preset",
        "host",
        "timeout",
        "task_timeout",
        "max_chars",
        "command",
        "parser",
        "path",
        "description",
        "skills",
        "cost",
        "forced_command",
        "max_calls_per_day",
        "footer",
        "aliases",
        "checks",
        "check_timeout",
        "watch",
    }
)
MAX_FOOTER_PATTERN = 300
MAX_ALIASES = 8
DEFAULT_CHECK_TIMEOUT = 120
MAX_CHECK_TIMEOUT = 1800  # with MAX_TASK_TIMEOUT, still below tasks.STALE_AFTER
NOT_ALIASES = frozenset({"user", "human", "unknown-agent"})  # names hail itself gives to senders
COSTS = ("low", "medium", "high")
ADVICE_KEYS = ("advice_command", "advice_agent_id", "advice_toolsets")  # read-only variants
JOURNAL_KEYS = frozenset({"retention_days"})


class ConfigError(ValueError):
    """The agents file is missing or invalid."""


@dataclass(frozen=True)
class Agent:
    name: str
    preset: str
    host: str | None = None
    timeout: int = DEFAULT_TIMEOUT
    task_timeout: int = DEFAULT_TASK_TIMEOUT  # the limit of a background task (hail send)
    max_chars: int = DEFAULT_MAX_CHARS
    command: str | None = None
    parser: str = "text"
    path: tuple[str, ...] = ()
    description: str = ""
    variables: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    skills: tuple[str, ...] = ()
    cost: str = "medium"
    forced_command: bool = False  # the server pins the command (authorized_keys command=): send the message only
    max_calls_per_day: int | None = None  # asks to this agent in any rolling 24 h, all callers together
    footer: str | None = None  # regex: the agent's own trailing status line, shown to you, kept from agents
    aliases: tuple[str, ...] = ()  # other names you call it by ("piclaw"); hail always records the real name
    checks: tuple[Check, ...] = ()  # commands hail runs after the agent's work (see rules.py)
    check_timeout: int = DEFAULT_CHECK_TIMEOUT  # for all the checks of one request together
    watch: bool = True  # tell Claude Code when a job this agent runs on its own goes wrong (see watch.py)

    @property
    def is_remote(self) -> bool:
        return self.host is not None


def config_path() -> Path:
    env = os.environ.get("HAIL_CONFIG")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".config" / "hail" / "agents.toml"


@dataclass(frozen=True)
class Config:
    agents: Mapping[str, Agent]
    policy: Policy
    telegram: Mapping[str, Any] | None
    retention_days: int | None = None  # [journal]: prune older messages automatically

    def resolve(self, name: str) -> str:
        """The configured name behind ``name`` (an alias, any case), or ``name`` unchanged when unknown."""
        wanted = name.strip().lower()
        if wanted in self.agents:
            return wanted
        for agent in self.agents.values():
            if wanted in agent.aliases:
                return agent.name
        return name

    def names(self) -> frozenset[str]:
        """Every name an agent answers to: configured names and their aliases."""
        return frozenset(self.agents).union(*(a.aliases for a in self.agents.values()))


def load_agents(path: Path | None = None) -> dict[str, Agent]:
    return dict(load_config(path).agents)


def load_config(path: Path | None = None) -> Config:
    path = path or config_path()
    return build_config(_read(path), path)


def build_config(data: Mapping[str, Any], path: Path) -> Config:
    """Validate what the agents file says; ``path`` is only named in the errors."""
    table = data.get("agents", {})
    if not isinstance(table, dict):
        raise ConfigError(f"{path}: [agents] must be a table")
    try:
        policy = parse_policy(data.get("policy"))
    except PolicyError as exc:
        raise ConfigError(f"{path}: {exc}") from None
    telegram = data.get("telegram")
    if telegram is not None and not isinstance(telegram, dict):
        raise ConfigError(f"{path}: [telegram] must be a table")
    agents = {name: parse_agent(name, raw) for name, raw in table.items()}
    _check_aliases(path, agents)
    _check_policy_names(path, policy, agents)
    return Config(
        agents=MappingProxyType(agents),
        policy=policy,
        telegram=telegram,
        retention_days=_retention(path, data.get("journal")),
    )


def _check_aliases(path: Path, agents: Mapping[str, Agent]) -> None:
    """An alias must point to one agent only, and never shadow another agent's name."""
    owner: dict[str, str] = {}
    for agent in agents.values():
        for alias in agent.aliases:
            if alias in agents:
                raise ConfigError(f"{path}: agent '{agent.name}': alias '{alias}' is the name of another agent")
            if alias in owner:
                raise ConfigError(f"{path}: alias '{alias}' is used by both '{owner[alias]}' and '{agent.name}'")
            owner[alias] = agent.name


def _check_policy_names(path: Path, policy: Policy, agents: Mapping[str, Agent]) -> None:
    """[policy] rules name agents by their real name: a rule keyed by an alias would silently never apply."""
    owner = {alias: a.name for a in agents.values() for alias in a.aliases}
    for table, rules in (("talk", policy.talk), ("act", policy.act)):
        for name in {*rules, *(t for targets in rules.values() for t in targets)}:
            if name in owner:
                raise ConfigError(
                    f"{path}: [policy.{table}] uses the alias '{name}': write the real name '{owner[name]}'"
                )


def _retention(path: Path, raw: Any) -> int | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: [journal] must be a table")
    unknown = set(raw) - JOURNAL_KEYS
    if unknown:
        raise ConfigError(f"{path}: [journal]: unknown key(s) {', '.join(sorted(unknown))}")
    days = raw.get("retention_days")
    if days is None:
        return None
    if not isinstance(days, int) or isinstance(days, bool) or days <= 0:
        raise ConfigError(f"{path}: [journal] retention_days must be a positive integer")
    return days


def _read(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"no agents file at {path} (run: hail init)")
    return parse_text(path.read_text(encoding="utf-8-sig"), path)


def parse_text(text: str, path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from None


def parse_agent(name: str, raw: Any) -> Agent:
    if not NAME_RE.match(name) or name in RESERVED_NAMES:
        raise ConfigError(f"invalid agent name '{name}' (lowercase, digits, - or _; not a command name)")
    if not isinstance(raw, dict):
        raise ConfigError(f"agent '{name}' must be a table")
    preset_name = str(raw.get("preset", "command"))
    try:
        preset = get_preset(preset_name)
    except ValueError as exc:
        raise ConfigError(f"agent '{name}': {exc}") from None
    command = raw.get("command")
    if command is not None and not isinstance(command, str):
        raise ConfigError(f"agent '{name}': 'command' must be a string")
    if preset_name == "command" and not command:
        raise ConfigError(f"agent '{name}': preset 'command' needs a 'command' value")
    host = _host(name, raw.get("host"))
    parser = str(raw.get("parser", preset.parser))
    try:
        parsers.validate(parser)
    except ValueError as exc:
        raise ConfigError(f"agent '{name}': {exc}") from None
    path = raw.get("path", [])
    if not isinstance(path, list) or not all(isinstance(p, str) for p in path):
        raise ConfigError(f"agent '{name}': 'path' must be a list of strings")
    timeout = _positive_int(name, raw, "timeout", DEFAULT_TIMEOUT)
    variables = {**preset.defaults, **_extra_vars(raw), **_advice_settings(name, preset_name, raw, command)}
    return Agent(
        name=name,
        preset=preset_name,
        host=host,
        timeout=timeout,
        task_timeout=_task_timeout(name, raw, timeout),
        max_chars=_positive_int(name, raw, "max_chars", DEFAULT_MAX_CHARS),
        command=command,
        parser=parser,
        path=tuple(path),
        description=str(raw.get("description", preset.description)),
        variables=MappingProxyType(variables),
        skills=_skills(name, raw.get("skills", [])),
        cost=_cost(name, raw.get("cost", "medium")),
        forced_command=_forced(name, raw, host),
        max_calls_per_day=_positive_int(name, raw, "max_calls_per_day", 0) if "max_calls_per_day" in raw else None,
        footer=_footer(name, raw["footer"]) if "footer" in raw else None,
        aliases=_aliases(name, raw.get("aliases", [])),
        checks=_checks(name, raw),
        check_timeout=_check_timeout(name, raw),
        watch=_flag(name, raw, "watch", True),
    )


def _checks(name: str, raw: dict[str, Any]) -> tuple[Check, ...]:
    try:
        checks = parse_checks(raw.get("checks", {}))
    except ValueError as exc:
        raise ConfigError(f"agent '{name}': {exc}") from None
    if checks and raw.get("forced_command"):
        raise ConfigError(f"agent '{name}': 'checks' cannot run: its server only runs its own command (forced_command)")
    return checks


def _check_timeout(name: str, raw: dict[str, Any]) -> int:
    value = _positive_int(name, raw, "check_timeout", DEFAULT_CHECK_TIMEOUT)
    if value > MAX_CHECK_TIMEOUT:
        raise ConfigError(f"agent '{name}': 'check_timeout' must be at most {MAX_CHECK_TIMEOUT}")
    return value


def _aliases(name: str, value: Any) -> tuple[str, ...]:
    """Other names for the agent: same rules as agent names, at most a few, never a command or its own name."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value) or len(value) > MAX_ALIASES:
        raise ConfigError(f"agent '{name}': 'aliases' must be a list of at most {MAX_ALIASES} names")
    found = tuple(dict.fromkeys(v.strip().lower() for v in value))
    for alias in found:
        if not NAME_RE.match(alias) or alias in RESERVED_NAMES | NOT_ALIASES or alias == name:
            raise ConfigError(
                f"agent '{name}': invalid alias '{alias}' (lowercase, digits, - or _; not a command or its own name)"
            )
    return found


def _footer(name: str, value: Any) -> str:
    """A regex for the agent's trailing status line: valid, short, and never matching a blank line."""
    if not isinstance(value, str) or not value or len(value) > MAX_FOOTER_PATTERN:
        raise ConfigError(f"agent '{name}': 'footer' must be a regular expression (1-{MAX_FOOTER_PATTERN} characters)")
    try:
        regex = re.compile(value)
    except re.error as exc:
        raise ConfigError(f"agent '{name}': 'footer' is not a valid regular expression ({exc})") from None
    if regex.search(""):
        raise ConfigError(f"agent '{name}': 'footer' matches an empty line, so it would take any line: anchor it")
    return value


def _advice_settings(name: str, preset_name: str, raw: dict[str, Any], command: str | None) -> dict[str, str]:
    """The read-only variants, checked to really be narrower than the full agent."""
    found: dict[str, str] = {}
    for key in ADVICE_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"agent '{name}': '{key}' must be a non-empty string")
        found[key] = value.strip()
    if "advice_toolsets" in found:
        found["advice_toolsets"] = _read_only_toolsets(name, found["advice_toolsets"])
    full = {
        "advice_agent_id": str(raw.get("agent_id", get_preset(preset_name).defaults.get("agent_id", ""))),
        "advice_command": (command or "").strip(),
    }
    for key, value in full.items():
        if found.get(key) and found[key] == value:
            raise ConfigError(f"agent '{name}': '{key}' must name a read-only variant, not the agent itself")
    return found


def _read_only_toolsets(name: str, value: str) -> str:
    items = [t.strip() for t in value.split(",")]
    bad = [t for t in items if t not in HERMES_READ_ONLY_TOOLSETS]
    if bad:
        allowed = ", ".join(sorted(HERMES_READ_ONLY_TOOLSETS))
        raise ConfigError(f"agent '{name}': 'advice_toolsets' may only list read-only toolsets ({allowed})")
    return ",".join(items)


def _skills(name: str, value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(s, str) and s.strip() for s in value):
        raise ConfigError(f"agent '{name}': 'skills' must be a list of words")
    return tuple(s.strip().lower() for s in value)


def _forced(name: str, raw: dict[str, Any], host: str | None) -> bool:
    value = _flag(name, raw, "forced_command", False)
    if value and host is None:
        raise ConfigError(f"agent '{name}': 'forced_command' needs a 'host' (it describes the SSH server)")
    return value


def _flag(name: str, raw: dict[str, Any], key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"agent '{name}': '{key}' must be true or false")
    return value


def _cost(name: str, value: Any) -> str:
    if value not in COSTS:
        raise ConfigError(f"agent '{name}': 'cost' must be one of {', '.join(COSTS)}")
    return str(value)


def _host(name: str, value: Any) -> str | None:
    if value is None or str(value).strip() in LOCAL_HOSTS:
        return None
    host = str(value).strip()
    if host.startswith("-") or not HOST_RE.match(host):
        raise ConfigError(f"agent '{name}': invalid host '{host}' (use an SSH alias or user@host)")
    return host


def _extra_vars(raw: dict[str, Any]) -> dict[str, str]:
    return {k: str(v) for k, v in raw.items() if k not in KNOWN_KEYS}


def _task_timeout(name: str, raw: dict[str, Any], timeout: int) -> int:
    value = _positive_int(name, raw, "task_timeout", min(max(timeout, DEFAULT_TASK_TIMEOUT), MAX_TASK_TIMEOUT))
    if "task_timeout" in raw and not timeout <= value <= MAX_TASK_TIMEOUT:
        raise ConfigError(
            f"agent '{name}': 'task_timeout' must be between 'timeout' ({timeout}) and {MAX_TASK_TIMEOUT}"
        )
    return value


def _positive_int(name: str, raw: dict[str, Any], key: str, default: int) -> int:
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ConfigError(f"agent '{name}': '{key}' must be a positive integer")
    return value
