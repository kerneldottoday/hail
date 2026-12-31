import { useEffect, useRef, useState } from "preact/hooks";
import { api, said } from "../api.ts";
import { Crate } from "../crate.tsx";
import type { Known } from "../health.ts";
import { naming, verdict, when, WORDS } from "../logic.ts";
import type { Line, Opened, Page, Written } from "../types.ts";
import { Write } from "./write.tsx";

const KINDS: Record<Line["kind"], string> = { ask: "", reply: "", error: "failed", uncertain: "uncertain", refused: "refused", human: "note", council: "to several agents" };

export function OpenJob({ page, known, job, refresh }: { page: Page; known: Known; job: Opened; refresh: () => void }) {
  const talk = useRef<HTMLDivElement>(null);
  const count = job.lines.length;
  const [file, setFile] = useState<Written | null>(null);
  useEffect(() => setFile(null), [job.thread, count, job.file]); // what it showed belongs to the last request
  // Opens on the last answer, read from its first line. Only the sheet scrolls, never the page.
  useEffect(() => {
    if (file) { talk.current?.scrollTo(0, 0); return; }
    const sheet = talk.current, said = sheet?.querySelectorAll<HTMLElement>(".said");
    const from = [...(said ?? [])].findLast((s) => s.dataset.kind === "reply") ?? said?.[said.length - 1];
    if (sheet && from) sheet.scrollTop = from.offsetTop;
  }, [job.thread, count, file]);
  // Opened, sent or sent again: what was pressed is gone, so the keyboard goes on from the title.
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { head.current?.focus({ preventScroll: true }); }, [job.thread]);
  useEffect(() => { if (document.activeElement === document.body) head.current?.focus({ preventScroll: true }); }, [job.state, count]);
  const agent = page.agents.find((a) => a.name === job.target);
  const title = job.lines.find((l) => l.kind === "ask")?.text ?? page.jobs.find((j) => j.thread === job.thread)?.title ?? job.thread;
  return (
    <Crate tone={job.state} class="big">
      <header>
        <p class="tag"><b>{WORDS[job.state]}</b>{job.stopped && <em>closed</em>}</p>
        <a class="button" href="#jobs">New job</a>
      </header>
      <h1 ref={head} tabIndex={-1} class={title.length > 90 ? "long" : ""}>{title.length > 220 ? `${title.slice(0, 219)}…` : title}</h1>
      <p class="verdict" role="status">{verdict(job, agent)}</p>
      <div class="sheet talk" ref={talk} tabIndex={0} aria-label={file ? file.name : "What was said"}>
        {file ? <Paper file={file} who={job.target} /> : job.lines.map((l) => <Said key={l.id} line={l} />)}
      </div>
      <Actions job={job} refresh={refresh} file={file} show={setFile} />
      {!job.stopped && job.target && job.state !== "running" && <Write key={job.thread} page={page} known={known} thread={job.thread} to={job.target} sent={refresh} />}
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

function Paper({ file, who }: { file: Written; who: string }) {
  return (
    <article class="said yours">
      <h2>{file.name}<em>written by {who}</em></h2>
      {file.text === null ? <p>This is not text, so it is not shown here. Open it from the folder below.</p> : <pre class="paper">{file.text}</pre>}
      {file.cut && <p class="wrong">Only the beginning is shown.</p>}
      <p class="soft">On this computer: <code>{file.path}</code></p>
    </article>
  );
}

type Doing = { job: Opened; refresh: () => void; file: Written | null; show: (file: Written | null) => void };

function Actions({ job, refresh, file, show }: Doing) {
  const [told, setTold] = useState("");
  const [sure, setSure] = useState(false);
  const names = useRef(naming());
  useEffect(() => { setTold(""); setSure(false); }, [job.thread, job.state]);
  const run = (work: () => Promise<string>) => () => { work().then(setTold, (e) => setTold(said(e))); };
  const answer = job.lines.filter((l) => l.kind === "reply").at(-1);
  const again = run(async () => {
    await api.again(job.thread, names.current.of([job.thread, job.lines.at(-1)?.id, job.task?.id]));
    setSure(false);
    refresh();
    return "";
  });
  const copy = run(async () => { await navigator.clipboard.writeText(answer?.text ?? ""); return "Copied."; });
  const save = run(async () => { keep(`${job.thread}.md`, (await api.markdown(job.thread)).text); return ""; });
  const read = run(async () => { setTold("Opening…"); show(await api.file(job.thread)); return ""; });
  const close = run(async () => { await api.close(job.thread, !job.stopped); refresh(); return ""; });
  const ended = job.state !== "running";
  return (
    <div class="actions">
      {job.file && <button class="button" onClick={file ? () => show(null) : read}>{file ? "Back to the answer" : `Open ${job.file}`}</button>}
      {answer && <button class="link" onClick={copy}>Copy the answer</button>}
      {job.lines.some((l) => l.id > 0) && <button class="link" onClick={save}>Save as a file</button>}
      {ended && job.can_repeat && !job.stopped && (
        <button class="link" aria-expanded={job.state === "failed" ? undefined : sure} onClick={job.state === "failed" ? again : () => setSure(!sure)}>Send it again</button>
      )}
      {job.lines.some((l) => l.id > 0) && (
        <button class="link" onClick={close} title={job.stopped ? "" : "No agent can ask or be asked anything more in this job. What is running goes on."}>{job.stopped ? "Allow messages again" : "Allow no more messages"}</button>
      )}
      <span role="status">{told}</span>
      {sure && (
        <p class="sure">
          {job.state === "uncertain" ? "Part of the work may already be done. Did you look?" : "The whole job will run a second time."}
          <button class="button" onClick={again}>{job.state === "uncertain" ? "I looked, send it again" : "Run it again"}</button>
        </p>
      )}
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
