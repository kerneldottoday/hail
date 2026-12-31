import { render } from "preact";
import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { api, said, Stopped, takeKey } from "./api.ts";
import { Crate } from "./crate.tsx";
import { doctor, type Known } from "./health.ts";
import { ended, news, route } from "./logic.ts";
import type { Asked, Opened, Page, Plan } from "./types.ts";
import { Agents } from "./views/agents.tsx";
import { FindAgents } from "./views/found.tsx";
import { Inbox } from "./views/inbox.tsx";
import { OpenJob } from "./views/job.tsx";
import { Wall } from "./views/wall.tsx";
import { Write } from "./views/write.tsx";

const BEAT = 1500, SLOW = 5000; // ms between two looks at the journal: page in front, page behind
const ROUND = 3_600_000; // ms between two looks at what agents do on their own
const SOURCE = "https://github.com/kerneldottoday/hail";

function App() {
  const [page, setPage] = useState<Page | null>(null);
  const [job, setJob] = useState<Opened | null>(null);
  const [missing, setMissing] = useState("");
  const [down, setDown] = useState("");
  const [find, setFind] = useState("");
  const [at, setAt] = useState(() => route(location.hash));
  const [prefer, setPrefer] = useState("");
  const [known, setKnown] = useState<Known>({});
  const [aloud, setAloud] = useState("");
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [plans, setPlans] = useState<Asked<Plan>>({});
  const health = useMemo(() => doctor(setKnown), []);
  const want = useRef({ job: at.job, find, turn: 0 });
  want.current.job = at.job;
  want.current.find = find;

  // The open job first: reading it is what makes it "seen". Not when nobody is looking.
  const refresh = useCallback(async () => {
    const turn = ++want.current.turn;
    const { job: open, find: words } = want.current;
    try {
      if (open && !document.hidden) {
        const told = await api.job(open).catch((e) => { if (e instanceof Stopped) throw e; return said(e); });
        if (turn !== want.current.turn) return;
        setMissing(typeof told === "string" ? told : "");
        setJob(typeof told === "string" ? null : told);
      }
      const next = await api.state(words);
      if (turn !== want.current.turn) return;
      setPage((was) => { if (was) setAloud((old) => ended(was.jobs, next.jobs) || old); return next; });
      setDown("");
    } catch (e) {
      setDown(said(e));
    }
  }, []);

  useEffect(() => { void refresh(); }, [at.job, refresh]);
  useEffect(() => { window.scrollTo(0, 0); }, [at.page, at.job]); // on a phone the job opens above the boxes
  useEffect(() => { const wait = setTimeout(() => void refresh(), 180); return () => clearTimeout(wait); }, [find, refresh]);
  useEffect(() => {
    const moved = () => { setAt(route(location.hash)); setNow(Date.now() / 1000); };
    addEventListener("hashchange", moved);
    return () => removeEventListener("hashchange", moved);
  }, []);
  const stamp = page?.stamp;
  useEffect(() => {
    let timer = 0, over = false;
    const beat = async () => {
      setNow(Date.now() / 1000);
      try {
        const told = await api.stamp();
        if (over) return;
        if (told.stamp !== stamp) await refresh(); // a new page brings its own stamp, and starts this again
        else setDown("");
        if (over) return;
      } catch (e) {
        if (over) return;
        setDown(said(e));
      }
      timer = window.setTimeout(beat, document.hidden ? SLOW : BEAT);
    };
    timer = window.setTimeout(beat, BEAT);
    const shown = () => { if (!document.hidden) void refresh(); };
    document.addEventListener("visibilitychange", shown);
    return () => { over = true; clearTimeout(timer); document.removeEventListener("visibilitychange", shown); };
  }, [stamp, page, refresh]);
  // Looked at when the page opens, not only when the inbox does: nobody goes and checks on a job that stopped.
  const feeds = page?.feeds ?? false, inInbox = at.page === "inbox";
  useEffect(() => {
    if (!feeds) return;
    const look = () => { api.planned().then((data) => setPlans({ data }), (e) => setPlans({ wrong: said(e) })); };
    look();
    const timer = setInterval(look, ROUND);
    return () => clearInterval(timer);
  }, [feeds, inInbox]);
  const marks = page?.agents.map((a) => {
    const last = page.jobs.find((j) => j.agents.includes(a.name));
    return { name: a.name, mark: `${a.calls_today} ${last?.thread} ${last?.state}` };
  }) ?? [];
  useEffect(() => health.look(marks, at.page === "agents"), [JSON.stringify(marks), at.page]);
  useEffect(() => { document.title = page ? news(page.jobs) : "hail"; }, [page]);
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, select");
      if (e.key === "Escape" && at.job && !typing) location.hash = "#jobs";
      if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey) {
        const box = document.getElementById("find");
        if (box) { e.preventDefault(); box.focus(); }
      }
    };
    addEventListener("keydown", keys);
    return () => removeEventListener("keydown", keys);
  }, [at.job]);

  if (!page) return <main class="alone"><h1>hail</h1><p role="status">{down || "Opening…"}</p></main>;
  const goWrite = (agent: string) => { setPrefer(agent); location.hash = "#jobs"; };
  return (
    <>
      <Rail page={page} at={at.page} wrong={plans.data?.items.filter((p) => p.problem).length ?? 0} />
      {(down || page.wrong) && (
        <p class="banner" role="alert">{down ? `${down} Jobs already sent go on. To come back, type hail again.` : `Your agents file cannot be read: ${page.wrong}`}</p>
      )}
      <p class="unseen" role="status">{aloud}</p>
      {at.page === "agents" && <Agents page={page} known={known} doctor={health} now={now} changed={setPage} write={goWrite} />}
      {at.page === "inbox" && <Inbox page={page} plans={plans} now={now} />}
      {at.page === "jobs" && (
        <main class="jobs" id="main">
          <div class="left">
            {!at.job ? <NewJob page={page} known={known} prefer={prefer} preferred={() => setPrefer("")} added={setPage} />
              : job?.thread === at.job ? <OpenJob page={page} known={known} job={job} refresh={() => void refresh()} />
              : <Crate tone="idle" class="big"><header><p class="tag"><b>{missing ? "Not found" : "Opening"}</b></p><a class="button" href="#jobs">New job</a></header><p>{missing}</p></Crate>}
          </div>
          <Wall page={page} open={at.job} now={now} find={find} setFind={setFind} />
        </main>
      )}
    </>
  );
}

type New = { page: Page; known: Known; prefer: string; preferred: () => void; added: (page: Page) => void };

function NewJob({ page, known, prefer, preferred, added }: New) {
  if (!page.agents.length) {
    return (
      <Crate tone="new" class="big">
        <h1>Who will do the work?</h1>
        <p class="lead">Add an agent, then hand it a job. hail tells you how it ended, and why.</p>
        {page.wrong ? <p class="wrong">Repair the agents file first: {page.file}</p> : <FindAgents page={page} added={added} />}
      </Crate>
    );
  }
  return (
    <Crate tone="new" class="big">
      <h1>What needs doing?</h1>
      <Write page={page} known={known} prefer={prefer} preferred={preferred} sent={(thread) => { location.hash = `#job/${thread}`; }} />
    </Crate>
  );
}

function Rail({ page, at, wrong }: { page: Page; at: string; wrong: number }) {
  const fresh = page.jobs.filter((j) => j.unread && j.state !== "running").length;
  const links: [string, string, number, string][] = [["jobs", "Jobs", fresh, "new"], ["agents", "Agents", 0, ""], ["inbox", "Inbox", wrong, "went wrong"]];
  return (
    <header class="rail">
      <a class="skip" href="#main" onClick={(e) => { e.preventDefault(); document.querySelector<HTMLElement>("#main a, #main button, #main textarea")?.focus(); }}>Skip to the page</a>
      <a class="name" href="#jobs">hail</a>
      <nav aria-label="Pages">
        {links.map(([key, word, n, what]) => (
          <a key={key} href={`#${key}`} aria-current={at === key ? "page" : undefined}>{word}{n > 0 && <b class={key === "inbox" ? "bad" : ""}>{n}<span class="unseen"> {what}</span></b>}</a>
        ))}
      </nav>
      <div class="about">
        <p>{page.machine ? `Running on ${page.machine}.` : "Only this computer can open this page."}</p>
        <p><a href={SOURCE} target="_blank" rel="noreferrer">hail {page.version}</a></p>
      </div>
    </header>
  );
}

function Outside({ used }: { used: boolean }) {
  return (
    <main class="alone">
      <h1>hail</h1>
      {used ? <p>This link has already been used. Open the address written in your terminal.</p> : <p>This page opens from a terminal. Type <code>hail</code> there, or open again the address it has written.</p>}
    </main>
  );
}

const root = document.getElementById("app");
// A new address pasted in this tab only changes what follows the "#": start again with it.
addEventListener("hashchange", () => { if (/^#(key|ticket)=/.test(location.hash)) location.reload(); });
void takeKey().then((way) => { if (root) render(way === "in" ? <App /> : <Outside used={way === "used"} />, root); });
