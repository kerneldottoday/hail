import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import { api, said } from "../api.ts";
import type { Known } from "../health.ts";
import { chosen, EMPTY, naming } from "../logic.ts";
import type { Agent, Draft, Page } from "../types.ts";

const kept = (thread: string) => `hail-draft-${thread}`;
const load = (thread: string): Draft => {
  try {
    return { ...EMPTY, ...JSON.parse(sessionStorage.getItem(kept(thread)) ?? "{}") };
  } catch {
    return EMPTY;
  }
};

type Props = { page: Page; known: Known; thread?: string; to?: string; prefer?: string; preferred?: () => void; sent: (thread: string) => void };

// The box where a job is written: a new one, or what comes next in an open one (`thread`).
export function Write({ page, known, thread = "", to = "", prefer = "", preferred, sent }: Props) {
  const [draft, setDraft] = useState<Draft>(() => load(thread));
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState("");
  const names = useMemo(() => {
    const at = `hail-sent-${thread}`;
    return naming({ read: () => sessionStorage.getItem(at), write: (text) => sessionStorage.setItem(at, text) });
  }, [thread]);
  const area = useRef<HTMLTextAreaElement>(null);
  const change = (part: Partial<Draft>) => setDraft((d) => ({ ...d, ...part }));
  const agent = to ? page.agents.find((a) => a.name === to) : chosen(draft, page.agents, page.first);
  useLayoutEffect(() => { sessionStorage.setItem(kept(thread), JSON.stringify(draft)); }, [draft, thread]);
  // Asked for once, on the Agents page: after that the choice belongs to the draft.
  useEffect(() => { if (prefer) { change({ agent: prefer }); preferred?.(); } }, [prefer]);
  useEffect(() => { if (!thread && !matchMedia("(pointer: coarse)").matches) area.current?.focus({ preventScroll: true }); }, [thread]);
  const [unfolded] = useState(() => Boolean(draft.expect || draft.advice));
  if (!agent) return <p class="soft">{to || "This agent"} is no longer in your agents file.</p>;

  const long = draft.message.trim().length > agent.max_chars;
  const expect = agent.can_expect && !draft.advice ? draft.expect.trim() : "";
  const send = async () => {
    if (busy || !draft.message.trim() || long) return;
    setBusy(true);
    setWrong("");
    const what = { agent: agent.name, message: draft.message, expect, mode: draft.advice ? "advice" : "action", thread };
    try {
      const { thread: at } = await api.send({ ...what, ref: names.of(what) });
      names.done();
      const blank = { ...EMPTY, agent: draft.agent };
      sessionStorage.setItem(kept(thread), JSON.stringify(blank)); // now: this box may be gone before it is drawn again
      setDraft(blank);
      sent(at);
    } catch (e) {
      setWrong(said(e));
    }
    setBusy(false);
  };
  const health = known[agent.name]?.health;
  return (
    <form class="write" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      {!to && <Who agents={page.agents} picked={agent} pick={(name) => change({ agent: name })} />}
      <label class="unseen" for={`say-${thread}`}>{thread ? `Answer ${agent.name}` : "What needs doing"}</label>
      <textarea id={`say-${thread}`} ref={area} rows={thread ? 2 : 7} value={draft.message} readOnly={busy}
        placeholder={thread ? `What comes next, for ${agent.name}` : "Compare today’s prices and write the report."}
        onInput={(e) => change({ message: e.currentTarget.value })}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void send(); } }} />
      {long && <p class="wrong">{draft.message.trim().length} characters: {agent.name} takes {agent.max_chars} at most.</p>}
      {thread ? (
        <details open={unfolded}>
          <summary>{agent.can_expect ? "Name a file, or ask for advice only" : "Ask for advice only"}</summary>
          <Options draft={draft} change={change} agent={agent} id={thread} />
        </details>
      ) : <Options draft={draft} change={change} agent={agent} id={thread} />}
      <div class="go">
        <button class="main" disabled={busy || long || !draft.message.trim()}>{busy ? "Sending…" : `Send to ${agent.name}`}</button>
        <span class="soft">{agent.host ? `Runs on ${agent.host}` : `Runs here, in ${page.folder}`}. {agent.task_minutes} min at most.</span>
      </div>
      {health?.state === "fail" && <p class="wrong">{agent.name} cannot be reached: {health.detail}</p>}
      {wrong && <p class="wrong" role="alert">{wrong}</p>}
    </form>
  );
}

function Who({ agents, picked, pick }: { agents: Agent[]; picked: Agent; pick: (name: string) => void }) {
  if (agents.length > 8) {
    return (
      <label class="who">For{" "}
        <select value={picked.name} onChange={(e) => pick(e.currentTarget.value)}>
          {agents.map((a) => <option key={a.name} value={a.name}>{a.name}{a.host && `, on ${a.host}`}</option>)}
        </select>
      </label>
    );
  }
  return (
    <fieldset class="who">
      <legend class="unseen">Who does it</legend>
      {agents.map((a) => (
        <label key={a.name} title={`${a.label}${a.host ? `, on ${a.host}` : ", on this computer"}`}>
          <input type="radio" name="who" checked={a.name === picked.name} onChange={() => pick(a.name)} /><span>{a.name}</span>
        </label>
      ))}
    </fieldset>
  );
}

function Options({ draft, change, agent, id }: { draft: Draft; change: (part: Partial<Draft>) => void; agent: Agent; id: string }) {
  const place = agent.host ? `on ${agent.host}` : "on this computer";
  return (
    <div class="options">
      {agent.can_expect && !draft.advice && (
        <p>
          <label for={`file-${id}`}>File it must write</label>
          <input id={`file-${id}`} type="text" value={draft.expect} spellcheck={false} autocomplete="off" placeholder="~/reports/prices.md" aria-describedby={`why-${id}`}
            onInput={(e) => change({ expect: e.currentTarget.value })} />
          <small id={`why-${id}`}>Optional. When {agent.name} says it is done, hail looks for this file {place}.</small>
        </p>
      )}
      <p>
        <label class="check"><input type="checkbox" checked={draft.advice} onChange={(e) => change({ advice: e.currentTarget.checked })} />Advice only</label>
        <small>{agent.advice_enforced ? `${agent.name} can read and answer, not change anything.` : `Only an instruction: hail cannot stop ${agent.name} from changing things.`}</small>
      </p>
    </div>
  );
}
