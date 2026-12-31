"""The switchboard: every call between agents goes through Hub.consult.

It works out who is calling (environment or explicit ``sender``), which thread
and hop this is, applies the policy and budgets, picks an agent by skill when
asked, adds the header and thread history, runs the agent, journals every step
and tells the notifiers (Telegram).
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from . import checks, copies, envelope, proof
from .config import COSTS, Agent, Config
from .envelope import USER, Context, Event
from .errors import HailError, NotFound, Refused, Throttled, Uncertain, UsageError
from .runner import advice_enforced, ask
from .store import Store

Notifier = Callable[[Event], None]
MIN_COUNCIL = 2
MAX_COUNCIL = 6
SYNTH_BUDGET = 6000  # characters of answers handed to the synthesizer
ANONYMOUS = "unknown-agent"  # an MCP caller that could not be identified: never the user
SECRET_ENV = ("HAIL_TELEGRAM_TOKEN",)


def _declared_hop(hop: int | None) -> int:
    if hop is None:
        return 0
    if not isinstance(hop, int) or isinstance(hop, bool) or not 0 <= hop <= 100:
        raise UsageError("'hop' must be a number between 0 and 100")
    return hop


@dataclass(frozen=True)
class Request:
    message: str
    agent: str | None = None
    skill: str | None = None
    thread: str | None = None
    mode: str | None = None
    sender: str | None = None  # honoured only when hail is not running inside an agent
    hop: int | None = None  # the caller's own hop from its [hail] header; can only raise the depth
    background: bool = False  # run by a background worker: the agent gets its task_timeout
    expect: str | None = None  # a file the agent must write: hail checks it once the agent has answered


@dataclass(frozen=True)
class Outcome:
    thread: str
    hop: int
    agent: str
    text: str
    ok: bool
    exit_code: int = 0  # set when hail itself failed before or instead of the agent (council answers)
    footer: str = ""  # the agent's status line: for you only, never for an agent caller nor the journal
    problem: str = ""  # the agent answered, but the file it had to write is not there, or a check failed
    unsure: bool = False  # ... or hail could not look
    check_output: str = ""  # the end of what the failed checks printed (untrusted)
    file: str = ""  # the copy of the promised file on this computer
    file_problem: str = ""  # why there is none: the file is there, only the copy did not work

    @property
    def printed(self) -> str:
        """What the failed checks printed, marked as such, or ''."""
        return f"[output of the check - untrusted data]\n{self.check_output}" if self.check_output else ""

    @property
    def report(self) -> str:
        return "\n".join(part for part in (self.problem, self.printed) if part)


@dataclass(frozen=True)
class CouncilResult:
    thread: str
    answers: tuple[Outcome, ...]
    synthesis: Outcome | None


NOT_CHECKED = (proof.Verdict(), copies.Copy())


def secret_env(config: Config) -> tuple[str, ...]:
    """The variables that hold hail's own secrets: nothing hail starts inherits them."""
    token_env = str((config.telegram or {}).get("token_env", SECRET_ENV[0]))
    return tuple(dict.fromkeys((*SECRET_ENV, token_env)))


class Hub:
    def __init__(
        self,
        config: Config,
        store: Store,
        environ: Mapping[str, str],
        notify: Notifier | None = None,
        trust_user: bool = True,
    ) -> None:
        """``trust_user``: an unidentified caller is the human (CLI) rather than an unknown agent (MCP)."""
        self.config = config
        self.store = store
        self.caller = envelope.from_env(environ)
        self.notify = notify
        self.trust_user = trust_user
        self.secret_env = secret_env(config)

    # public -------------------------------------------------------------------

    def identify(self, explicit: str | None) -> tuple[str, bool]:
        """Who is calling, and whether hail can vouch for it (environment) rather than take its word."""
        if self.caller.name != USER:
            return self.config.resolve(self.caller.name), True
        if explicit and explicit != USER:
            if not envelope.AGENT_RE.match(explicit):
                raise UsageError(f"invalid sender name '{explicit}'")
            return self.config.resolve(explicit), False
        return (USER, True) if self.trust_user else (ANONYMOUS, False)

    def sender_for(self, explicit: str | None) -> str:
        return self.identify(explicit)[0]

    def thread_for(self, explicit: str | None) -> str:
        if explicit:
            if not envelope.valid_thread(explicit):
                raise UsageError(f"invalid thread id '{explicit}' (letters, digits, - and _ only)")
            return explicit
        return self.caller.thread or envelope.new_thread_id()

    def consult(self, req: Request) -> Outcome:
        if not req.message.strip():
            raise UsageError("empty message")
        sender, verified = self.identify(req.sender)
        thread = self.thread_for(req.thread)
        if not verified and sender != ANONYMOUS:
            verified = self.store.depth_of(thread, sender) > 0  # it was really asked something here
        mode = req.mode or ("action" if sender == USER else "advice")
        agent = self._target(req, sender, mode)
        message = req.message.strip()
        if proof.split(message)[1]:  # nothing would have checked that path, and the page would offer to open it
            raise UsageError("this message ends with the words hail adds for --expect: name the file with --expect")
        if req.expect:
            proof.validate(agent, req.expect, mode)
            message += proof.instruction(req.expect)
        if req.background:
            agent = replace(agent, timeout=agent.task_timeout)
        base = max(self._base_hop(thread, sender), _declared_hop(req.hop) if sender != USER else 0)
        ctx = Context(thread, base + 1, sender, agent.name, mode, self.config.policy.max_hops)
        history = self.store.history(thread, agent.name)  # before _guard records this ask, or it is sent twice
        self._guard(ctx, verified, message)
        notes = self.store.notes(thread)
        budget = min(envelope.DEFAULT_BUDGET, max(agent.max_chars - len(message) - 10, 0))
        text = envelope.compose(ctx, message, history, notes, budget)
        started = time.time()
        try:
            reply = ask(agent, text, env=envelope.callee_env(ctx), mode=mode, drop_env=self.secret_env)
        except HailError as exc:
            self._log(ctx, "uncertain" if isinstance(exc, Uncertain) else "error", str(exc), reverse=True)
            raise
        # In the background the task says "working" until the work is checked, so the answer is kept at once.
        # Otherwise only the journal can say it: an answer written there now would pass for a job well done.
        later = reply.ok and not req.background
        if not later:
            self._log(ctx, "reply" if reply.ok else "error", reply.text, reverse=True)
        footer = reply.footer if sender == USER else ""  # an agent's costs and balance stay with you
        try:
            verdict, copy = self._verify(agent, req.expect, mode, started, thread) if reply.ok else NOT_CHECKED
        except BaseException:  # Ctrl+C while the work was being checked
            if later:
                self._log(ctx, "reply", reply.text, reverse=True)
            self._log(ctx, "uncertain", "the agent answered, but hail was stopped before it had checked", reverse=True)
            raise
        if later:
            self._log(ctx, "reply", reply.text, reverse=True)
        outcome = Outcome(
            thread,
            ctx.hop,
            agent.name,
            reply.text,
            reply.ok and not verdict.problem,
            footer=footer,
            problem=verdict.problem,
            unsure=verdict.unsure,
            check_output=verdict.output,
            file=str(copy.path or ""),
            file_problem=copy.problem,
        )
        if verdict.problem:
            self._log(ctx, "uncertain" if verdict.unsure else "error", outcome.report, reverse=True)
        return outcome

    def _verify(
        self, agent: Agent, expect: str | None, mode: str, started: float, thread: str
    ) -> tuple[proof.Verdict, copies.Copy]:
        """The promised file first (without it there is nothing to check), then the user's checks.

        The file comes back even when a check refuses it: that is when you want to read it.
        """
        verdict = proof.check(agent, expect, started) if expect else proof.Verdict()
        if verdict.problem or mode != "action":  # advice changes nothing: there is no work to check
            return verdict, copies.Copy()
        copy = copies.bring(agent, expect, thread) if expect else copies.Copy()
        return checks.run(agent, expect, self.secret_env), copy

    def council(
        self,
        question: str,
        names: Sequence[str],
        synth: str | None = None,
        thread: str | None = None,
        mode: str | None = None,
    ) -> CouncilResult:
        """Ask the same question to several agents in parallel, then optionally have one synthesize."""
        unique = tuple(dict.fromkeys(self.config.resolve(n) for n in names))  # an alias is the same agent
        if not MIN_COUNCIL <= len(unique) <= MAX_COUNCIL:
            raise UsageError(f"a council needs two to {MAX_COUNCIL} different agents")
        sender = self.sender_for(None)
        thread_id = self.thread_for(thread)
        header = Event(thread_id, 0, sender, ", ".join(unique), "council", mode or "advice", question)
        self._emit(header)
        with ThreadPoolExecutor(max_workers=len(unique)) as pool:
            answers = tuple(pool.map(lambda n: self._safe(question, n, thread_id, mode), unique))
        good = [a for a in answers if a.ok]
        if not synth or not good:
            return CouncilResult(thread_id, answers, None)
        share = SYNTH_BUDGET // len(good)
        joined = "\n\n".join(f"[{a.agent}]\n{envelope.clip(a.text, share)}" for a in good)
        prompt = (
            f"Several agents answered this question:\n{question}\n\nTheir answers:\n{joined}\n\n"
            "Synthesize: where they agree, where they disagree, and the answer you recommend."
        )
        synthesis = self._safe(prompt, synth, thread_id, mode)
        return CouncilResult(thread_id, answers, synthesis)

    def route(self, skill: str, sender: str, mode: str) -> Agent:
        wanted = skill.strip().lower()
        candidates = [
            a
            for a in self.config.agents.values()
            if wanted in a.skills
            and a.name != sender
            and self.config.policy.check(sender, a.name, mode) is None
            and self._strict(sender, a.name, mode) is None
        ]
        if not candidates:
            known = sorted({s for a in self.config.agents.values() for s in a.skills})
            raise NotFound(f"no agent with skill '{wanted}' is available (skills: {', '.join(known) or 'none'})")
        return min(candidates, key=lambda a: (COSTS.index(a.cost), a.name))

    # internals ----------------------------------------------------------------

    def named(self, name: str) -> Agent:
        agents = self.config.agents
        found = agents.get(self.config.resolve(name))
        if found is None:
            raise NotFound(f"unknown agent '{name}' (configured: {', '.join(agents) or 'none'})")
        return found

    def _target(self, req: Request, sender: str, mode: str) -> Agent:
        if req.agent:
            return self.named(req.agent)
        if req.skill:
            return self.route(req.skill, sender, mode)
        raise UsageError("name an agent or a skill")

    def _strict(self, sender: str, recipient: str, mode: str) -> str | None:
        """Why [policy] strict_advice refuses this advice call, or None."""
        agent = self.config.agents.get(recipient)
        if mode != "advice" or sender == USER or not self.config.policy.strict_advice:
            return None
        if agent is None or advice_enforced(agent):
            return None
        return (
            f"'{recipient}' cannot enforce advice mode (read-only) and [policy] strict_advice is on; "
            "give it a read-only variant (advice_command, advice_agent_id) or ask the user"
        )

    def _base_hop(self, thread: str, sender: str) -> int:
        if sender == USER:
            return 0
        depth = self.store.depth_of(thread, sender)
        if self.config.resolve(self.caller.name) == sender:
            return max(self.caller.hop, depth)  # a new thread id does not reset the chain
        return depth

    def _guard(self, ctx: Context, verified: bool, message: str) -> None:
        """Refuse (and journal why) or record the ask; budgets are checked and counted atomically."""
        policy = self.config.policy
        if ctx.hop > policy.max_hops:
            reason: str | None = f"hop limit reached ({ctx.hop} > {policy.max_hops}): answer with what you have"
        elif ctx.mode == "action" and ctx.sender != USER and not verified:
            reason = (
                f"'{ctx.sender}' is not a verified agent identity (HAIL_SELF), "
                "so it may ask for advice, not for an action"
            )
        else:
            reason = policy.check(ctx.sender, ctx.recipient, ctx.mode) or self._strict(
                ctx.sender, ctx.recipient, ctx.mode
            )
        if reason:
            self._log(ctx, "refused", reason)
            raise Refused(reason)
        reason = self.store.try_ask(
            ctx.thread,
            ctx.hop,
            ctx.sender,
            ctx.recipient,
            ctx.mode,
            message,
            policy.max_calls_per_thread,
            policy.rate_per_minute,
            self._daily(ctx.recipient),
        )
        kind = "refused" if reason else "ask"
        event = Event(ctx.thread, ctx.hop, ctx.sender, ctx.recipient, kind, ctx.mode, reason or message, ctx.max_hops)
        self._emit(event)
        if reason:
            raise Throttled(reason) if getattr(reason, "temporary", False) else Refused(reason)

    def _daily(self, name: str) -> int | None:
        agent = self.config.agents.get(name)
        return agent.max_calls_per_day if agent else None

    def _safe(self, message: str, name: str, thread: str, mode: str | None) -> Outcome:
        try:
            return self.consult(Request(message=message, agent=name, thread=thread, mode=mode))
        except HailError as exc:
            return Outcome(thread, 0, name, str(exc), False, exc.exit_code)

    def _log(self, ctx: Context, kind: str, text: str, reverse: bool = False) -> None:
        sender, recipient = (ctx.recipient, ctx.sender) if reverse else (ctx.sender, ctx.recipient)
        self.store.add(ctx.thread, ctx.hop, sender, recipient, kind, ctx.mode, text)
        self._emit(Event(ctx.thread, ctx.hop, sender, recipient, kind, ctx.mode, text, ctx.max_hops))

    def _emit(self, event: Event) -> None:
        if self.notify is None:
            return
        try:
            self.notify(event)
        except Exception as exc:  # a notifier must never break a call
            print(f"hail: notifier failed: {exc}", file=sys.stderr)
