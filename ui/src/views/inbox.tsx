import { useEffect, useState } from "preact/hooks";
import { api, said } from "../api.ts";
import { ago, when } from "../logic.ts";
import type { Listed, Page, Plan, Report } from "../types.ts";

const DOCS = "https://github.com/kerneldottoday/hail#jobs-and-inbox";
type Asked<T> = { data?: Listed<T>; wrong?: string };

export function Inbox({ page, now }: { page: Page; now: number }) {
  const [reports, setReports] = useState<Asked<Report>>({});
  const [plans, setPlans] = useState<Asked<Plan>>({});
  const [open, setOpen] = useState<{ report: Report; text?: string; wrong?: string } | null>(null);
  const load = () => {
    api.inbox().then((data) => setReports({ data }), (e) => setReports({ wrong: said(e) }));
    api.planned().then((data) => setPlans({ data }), (e) => setPlans({ wrong: said(e) }));
  };
  useEffect(() => { if (page.feeds) load(); }, [page.feeds]);
  if (!page.feeds) return <Nothing />;
  const read = async (report: Report) => {
    setOpen({ report });
    try {
      const { text } = await api.read(report.agent, report.id);
      setOpen({ report, text });
      setReports(({ data }) => ({ data: data && { ...data, items: data.items.map((r) => (r.agent === report.agent && r.id === report.id ? { ...r, seen: true } : r)) } }));
    } catch (e) {
      setOpen({ report, wrong: said(e) });
    }
  };
  const unread = reports.data?.items.filter((r) => !r.seen).length ?? 0;
  return (
    <main class="plain" id="main">
      <h1>Inbox</h1>
      <p class="lead">What your agents delivered on their own, and what they have planned. Reading it wakes nobody up.</p>
      <div class="columns even">
        <div>
          <section class="panel">
            <h2>Delivered{unread > 0 && <b class="count">{unread} new</b>}</h2>
            <Trouble asked={reports} />
            {reports.data && !reports.data.items.length && <p class="soft">Nothing yet.</p>}
            <ul class="mail">
              {reports.data?.items.map((r) => (
                <li key={`${r.agent}/${r.id}`}>
                  <button class={r.seen ? "" : "unread"} aria-pressed={open?.report.id === r.id && open.report.agent === r.agent} onClick={() => void read(r)}>
                    <b>{r.from || r.id}</b><span class="soft">{r.agent} · {ago(r.ts, now)}</span><span class="line">{r.preview}</span>
                  </button>
                </li>
              ))}
            </ul>
            {unread > 0 && <button class="link" onClick={() => { api.clear().then((data) => setReports({ data }), (e) => setReports({ wrong: said(e) })); }}>Mark all as read</button>}
          </section>
          <section class="panel">
            <h2>Planned</h2>
            <Trouble asked={plans} />
            {plans.data && !plans.data.items.length && <p class="soft">Nothing planned.</p>}
            <ul class="mail">
              {plans.data?.items.map((p) => (
                <li key={`${p.agent}/${p.id}`} class={p.active ? "" : "off"}>
                  <b>{p.name || p.id}</b><span class="soft">{p.agent} · {p.active ? (p.next ? `next ${when(p.next)}` : p.schedule) : "paused"}</span>
                  <span class="line soft">{p.schedule}{p.last ? ` · last ${ago(p.last, now)}${p.last_status && `, ${p.last_status}`}` : ""}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
        <section class="panel reading" aria-live="polite">
          {open ? (
            <>
              <h2>{open.report.from || open.report.id}</h2>
              <p class="soft">Written by {open.report.agent}, {when(open.report.ts)}. Check it before you rely on it.</p>
              {open.wrong ? <p class="wrong">{open.wrong}</p> : <pre>{open.text ?? "Opening…"}</pre>}
            </>
          ) : <p class="soft">Choose a report to read it here.</p>}
        </section>
      </div>
    </main>
  );
}

function Trouble({ asked }: { asked: Asked<unknown> }) {
  if (asked.wrong) return <p class="wrong" role="alert">{asked.wrong}</p>;
  if (!asked.data) return <p class="soft">Asking your agents…</p>;
  return <>{asked.data.errors.map((e) => <p key={e} class="wrong">{e}</p>)}</>;
}

function Nothing() {
  return (
    <main class="plain" id="main">
      <h1>Inbox</h1>
      <p class="lead">Reports from agents that work on a schedule arrive here.</p>
      <p>Hermes does this out of the box. Any other agent can, with one line in the agents file: <a href={DOCS} target="_blank" rel="noreferrer">how it works</a>.</p>
    </main>
  );
}
