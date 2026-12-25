import { useEffect, useRef, useState } from "preact/hooks";
import { api, said } from "../api.ts";
import type { Known } from "../health.ts";
import { ago } from "../logic.ts";
import type { Agent, Health, Page } from "../types.ts";
import { FindAgents } from "./found.tsx";

type Doctor = { test: (name: string) => void; forget: (name: string) => void };
type Props = { page: Page; known: Known; doctor: Doctor; now: number; changed: (page: Page) => void; write: (agent: string) => void };

const TONE: Record<Health["state"], string> = { ok: "done", new: "idle", doubt: "uncertain", fail: "failed" };

function sentence(h: Health, now: number): string {
  const time = h.last ? ago(h.last, now) : "";
  if (h.state === "ok") return `Answered ${time}`;
  if (h.state === "new") return "There, never asked yet";
  if (h.state === "doubt") return `Its last job did not work, ${time}`;
  return "Cannot be reached";
}

export function Agents({ page, known, doctor, now, changed, write }: Props) {
  const head = useRef<HTMLHeadingElement>(null);
  return (
    <main class="plain" id="main">
      <h1 ref={head} tabIndex={-1}>Agents</h1>
      <p class="lead">Who can take a job, here or on a machine you reach over SSH.</p>
      <div class="columns">
        <div class="cards">
          {page.agents.map((a) => (
            <Card key={a.name} agent={a} known={known[a.name]} now={now} test={() => doctor.test(a.name)} write={() => write(a.name)}
              removed={(next) => { doctor.forget(a.name); changed(next); head.current?.focus(); }} />
          ))}
          {!page.agents.length && <p>No agent yet. Add the first one from this list.</p>}
        </div>
        <aside>
          <h2 class="over">Add an agent</h2>
          <FindAgents page={page} added={changed} />
          <p class="soft">Everything is written in <code>{page.file}</code>. Checks, limits and who may ask whom are set there.</p>
        </aside>
      </div>
    </main>
  );
}

type CardProps = { agent: Agent; known: Known[string] | undefined; now: number; test: () => void; write: () => void; removed: (page: Page) => void };

function Card({ agent: a, known, now, test, write, removed }: CardProps) {
  const [sure, setSure] = useState(false);
  const [wrong, setWrong] = useState("");
  const h = known?.health;
  const confirm = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (sure) confirm.current?.focus(); }, [sure]);
  const facts: [string, string][] = [
    ["runs", a.host ? `on ${a.host}` : "on this computer"],
    ["advice", a.advice_enforced ? "read-only, enforced" : "an instruction only"],
    ["today", `${a.calls_today} job${a.calls_today === 1 ? "" : "s"}${a.daily_cap ? ` of ${a.daily_cap}` : ""}`],
    ...(a.aliases.length ? [["also", a.aliases.join(", ")] as [string, string]] : []),
    ...(a.skills.length ? [["skills", a.skills.join(", ")] as [string, string]] : []),
    ...(a.checks.length ? [["checks", a.checks.map((c) => (c.file ? `${c.name} (${c.file})` : c.name)).join(", ")] as [string, string]] : []),
  ];
  const remove = () => { api.remove(a.name).then(removed, (e) => setWrong(said(e))); };
  return (
    <article class="card">
      <h2>{a.name}</h2>
      <p class="soft">{a.description || a.label}</p>
      <p class="state" role="status">
        <span class={`dot ${h ? TONE[h.state] : "wait"}`} aria-hidden="true" />
        {known?.busy === "test" ? "Waiting for its answer…" : h ? sentence(h, now) : "Looking…"}
      </p>
      {h?.problem && <p class="why">{h.problem}</p>}
      {h?.state === "fail" && <p class="why">{h.detail}</p>}
      <dl>{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {sure ? (
        <p class="sure">Remove {a.name}? Its jobs stay in the journal.
          <button ref={confirm} class="button" onClick={remove}>Remove</button><button class="link" onClick={() => setSure(false)}>Keep it</button></p>
      ) : (
        <p class="actions">
          <button class="button" onClick={write}>Give it a job</button>
          <button class="link" disabled={Boolean(known?.busy)} onClick={test} title="Sends one short real message, and waits for the answer">Test</button>
          <button class="link" onClick={() => setSure(true)}>Remove</button>
        </p>
      )}
      {wrong && <p class="wrong" role="alert">{wrong}</p>}
    </article>
  );
}
