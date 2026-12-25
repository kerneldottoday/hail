import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Crate } from "../crate.tsx";
import { ago, pile, visible, WORDS, type View } from "../logic.ts";
import type { Job, Page, State } from "../types.ts";

const LEGEND: [State, string][] = [
  ["running", "The agent has it. You can close this page."],
  ["done", "It answered. If you named a file, hail found it."],
  ["failed", "It did not work. The reason is written on the box."],
  ["uncertain", "No answer came back. Look before you send it again."],
];

type Props = { page: Page; open: string; now: number; find: string; setFind: (text: string) => void };

export function Wall({ page, open, now, find, setFind }: Props) {
  const [view, setView] = useState<View>("all");
  const [agent, setAgent] = useState("");
  const jobs = visible(page.jobs, view, agent, open);
  const names = [...new Set(page.jobs.flatMap((j) => j.agents))].sort();
  const count = (v: View) => visible(page.jobs, v, agent).length;
  const views: [View, string][] = [["all", "All"], ["running", "Working"], ["check", "To check"], ["unread", "New"]];
  if (!page.jobs.length && !find) return <Legend />;
  return (
    <section class="wall" aria-label="Your jobs">
      <div class="sort">
        <div class="views" role="group" aria-label="Show">
          {views.map(([v, word]) => (
            <button key={v} class="link" aria-pressed={view === v} onClick={() => setView(v)}>
              {word}{v !== "all" && count(v) > 0 && <b>{count(v)}</b>}
            </button>
          ))}
        </div>
        {names.length > 1 && (
          <label class="pick"><span class="unseen">Agent</span>
            <select value={agent} onChange={(e) => setAgent(e.currentTarget.value)}>
              <option value="">every agent</option>
              {names.map((n) => <option key={n}>{n}</option>)}
            </select>
          </label>
        )}
        <input id="find" type="search" placeholder="Search every job" aria-label="Search every job" value={find} onInput={(e) => setFind(e.currentTarget.value)} />
      </div>
      {jobs.length ? <Pile jobs={jobs} open={open} now={now} cut={page.cut && !find} /> : <p class="none">{find ? `Nothing about “${find}”.` : "Nothing here."}</p>}
    </section>
  );
}

function Pile({ jobs, open, now, cut }: { jobs: Job[]; open: string; now: number; cut: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const watch = new ResizeObserver(([e]) => e && setWidth(e.contentRect.width));
    if (box.current) { setWidth(box.current.clientWidth); watch.observe(box.current); }
    return () => watch.disconnect();
  }, []);
  const moves = useMoves(jobs);
  const { columns, shown, rows } = pile(width, jobs.length, width < 480 ? 18 : 30);
  const rest = jobs.slice(shown);
  return (
    <div ref={box}>
      {width > 0 && (
        <ol class="pile" style={{ "--columns": columns, "--rows": rows }}>
          {jobs.slice(0, shown).map((j, i) => {
            const behind = rows - 1 - Math.floor(i / columns); // each row stands one step in front of the one above
            return (
              <li key={j.thread} style={{ "--behind": behind, zIndex: rows - behind }}>
                <a href={`#job/${j.thread}`} aria-current={open === j.thread ? "true" : undefined} class={moves[j.thread] ?? ""}>
                  <Crate tone={j.state} class={j.unread ? "unread" : ""}>
                    <span class="tag"><b>{WORDS[j.state]}</b>{j.unread && <em>new</em>}</span>
                    <strong>{j.title || "(no text)"}</strong>
                    {j.note && j.state !== "running" && <span class="why">{j.note}</span>}
                    <span class="foot">{j.agents.join(", ") || "?"}<time>{ago(j.last_ts, now)}</time></span>
                  </Crate>
                </a>
              </li>
            );
          })}
        </ol>
      )}
      {rest.length > 0 && (
        <details class="older">
          <summary>{rest.length} older</summary>
          <ol>
            {rest.map((j) => (
              <li key={j.thread}>
                <a href={`#job/${j.thread}`} aria-current={open === j.thread ? "true" : undefined}>
                  <span class={`chip ${j.state}`}>{WORDS[j.state]}</span>
                  <span class="line">{j.title || "(no text)"}</span>
                  <span class="soft">{j.agents.join(", ")} · {ago(j.last_ts, now)}</span>
                </a>
              </li>
            ))}
          </ol>
          {cut && <p class="soft">Older jobs are not listed: the search looks at all of them.</p>}
        </details>
      )}
    </div>
  );
}

// A box that was not there lands; one whose job has just ended hops. Nothing moves when the page opens.
function useMoves(jobs: Job[]): Record<string, string> {
  const before = useRef<Record<string, State> | null>(null);
  const [moves, setMoves] = useState<Record<string, string>>({});
  useEffect(() => {
    const was = before.current;
    before.current = { ...was, ...Object.fromEntries(jobs.map((j) => [j.thread, j.state])) };
    if (!was) return;
    const fresh = jobs.flatMap((j): [string, string][] => {
      const old = was[j.thread];
      if (old === undefined) return j.state === "running" ? [[j.thread, "lands"]] : [];
      return old === "running" && j.state !== "running" ? [[j.thread, "back"]] : [];
    });
    if (fresh.length) setMoves((m) => ({ ...m, ...Object.fromEntries(fresh) }));
  }, [jobs]);
  return moves;
}

function Legend() {
  return (
    <section class="wall" aria-label="How a job can end">
      <h2>Every job is a box. Its colour says how it ended.</h2>
      <ul class="pile legend" style={{ "--columns": 2, "--rows": 2 }}>
        {LEGEND.map(([state, text], i) => (
          <li key={state} style={{ "--behind": i < 2 ? 1 : 0, zIndex: i < 2 ? 1 : 2 }}>
            <Crate tone={state}><span class="tag"><b>{WORDS[state]}</b></span><strong>{text}</strong></Crate>
          </li>
        ))}
      </ul>
    </section>
  );
}
