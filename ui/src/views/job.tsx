import { useEffect, useRef, useState } from "preact/hooks";
import { api, said } from "../api.ts";
import { Crate } from "../crate.tsx";
import { naming, verdict, when, WORDS } from "../logic.ts";
import type { Line, Opened, Page } from "../types.ts";
import { Write } from "./write.tsx";

const KINDS: Record<Line["kind"], string> = { ask: "", reply: "", error: "failed", uncertain: "uncertain", refused: "refused", human: "note", council: "to several agents" };

export function OpenJob({ page, job, refresh }: { page: Page; job: Opened; refresh: () => void }) {
  const talk = useRef<HTMLDivElement>(null);
  const count = job.lines.length;
  // Opens on the last answer, read from its first line. Only the sheet scrolls, never the page.
  useEffect(() => {
    const sheet = talk.current, said = sheet?.querySelectorAll<HTMLElement>(".said");
    const from = [...(said ?? [])].findLast((s) => s.dataset.kind === "reply") ?? said?.[said.length - 1];
    if (sheet && from) sheet.scrollTop = from.offsetTop;
  }, [job.thread, count]);
  const agent = page.agents.find((a) => a.name === job.target);
  const title = job.lines.find((l) => l.kind === "ask")?.text ?? page.jobs.find((j) => j.thread === job.thread)?.title ?? job.thread;
  return (
    <Crate tone={job.state} class="big">
      <header>
        <p class="tag"><b>{WORDS[job.state]}</b>{job.stopped && <em>closed</em>}</p>
        <a class="button" href="#jobs">New job</a>
      </header>
      <h1 class={title.length > 90 ? "long" : ""}>{title.length > 220 ? `${title.slice(0, 219)}…` : title}</h1>
      <div class="sheet talk" ref={talk} tabIndex={0} aria-label="What was said">
        {job.lines.map((l) => <Said key={l.id} line={l} />)}
        <p class="verdict" role="status">{verdict(job, agent)}</p>
      </div>
      <Actions job={job} refresh={refresh} />
      {!job.stopped && job.target && job.state !== "running" && <Write key={job.thread} page={page} thread={job.thread} to={job.target} sent={refresh} />}
    </Crate>
  );
}

function Said({ line }: { line: Line }) {
  const word = KINDS[line.kind];
  return (
    <article data-kind={line.kind} class={`said ${line.untrusted ? "theirs" : "yours"}`}>
      <h2>{line.who}{word && <em>{word}</em>}{line.mode === "advice" && line.kind === "ask" && <em>advice only</em>}<time>{when(line.ts)}</time></h2>
      <pre>{line.text}</pre>
      {line.expect && <p class="soft">File to write: <code>{line.expect}</code></p>}
    </article>
  );
}

function Actions({ job, refresh }: { job: Opened; refresh: () => void }) {
  const [told, setTold] = useState("");
  const [sure, setSure] = useState(false);
  const names = useRef(naming());
  useEffect(() => { setTold(""); setSure(false); }, [job.thread, job.state]);
  const run = (work: () => Promise<string>) => () => { work().then(setTold, (e) => setTold(said(e))); };
  const answer = job.lines.filter((l) => l.kind === "reply").at(-1);
  const again = run(async () => {
    if (job.state === "uncertain" && !sure) { setSure(true); return ""; }
    await api.again(job.thread, names.current.of([job.thread, job.lines.at(-1)?.id, job.task?.id]));
    setSure(false);
    refresh();
    return "";
  });
  const copy = run(async () => { await navigator.clipboard.writeText(answer?.text ?? ""); return "Copied."; });
  const save = run(async () => { keep(`${job.thread}.md`, (await api.markdown(job.thread)).text); return ""; });
  const close = run(async () => { await api.close(job.thread, !job.stopped); refresh(); return ""; });
  const ended = job.state !== "running";
  return (
    <div class="actions">
      {answer && <button class="link" onClick={copy}>Copy the answer</button>}
      {job.lines.some((l) => l.id > 0) && <button class="link" onClick={save}>Save as a file</button>}
      {ended && job.can_repeat && !job.stopped && <button class="link" onClick={again}>{sure ? "I looked, send it again" : "Send it again"}</button>}
      {job.lines.some((l) => l.id > 0) && (
        <button class="link" onClick={close} title={job.stopped ? "" : "No agent can ask or be asked anything more in this job. What is running goes on."}>{job.stopped ? "Reopen" : "Close this job"}</button>
      )}
      <span role="status">{told}</span>
    </div>
  );
}

function keep(name: string, text: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}
