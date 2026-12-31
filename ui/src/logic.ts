// Small decisions of the page, without the page: tested on their own.
import type { Agent, Draft, Job, Opened, Plan, State } from "./types.ts";

export const WORDS: Record<State, string> = { running: "Working", done: "Done", failed: "Failed", uncertain: "Uncertain", idle: "Quiet" };
export type View = "all" | "running" | "check" | "unread";
export type Route = { page: "jobs" | "agents" | "inbox"; job: string };

export function ago(ts: number, now: number): string {
  const s = Math.max(0, Math.floor(now - ts));
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const days = Math.floor(s / 86400);
  return days < 14 ? `${days} day${days > 1 ? "s" : ""} ago` : new Date(ts * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export const when = (ts: number) => new Date(ts * 1000).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export function route(hash: string): Route {
  const [page = "", job = ""] = hash.replace(/^#/, "").split("/");
  if (page === "job" && /^[A-Za-z0-9_-]{1,64}$/.test(job)) return { page: "jobs", job };
  return { page: page === "agents" || page === "inbox" ? page : "jobs", job: "" };
}

// The open job stays in the list it was opened from, even once it is read.
export function visible(jobs: Job[], view: View, agent: string, open = ""): Job[] {
  return jobs.filter((j) => j.thread === open ||
    ((!agent || j.agents.includes(agent)) &&
    (view === "all" || (view === "running" && j.state === "running") || (view === "check" && j.to_check) || (view === "unread" && j.unread))));
}

// The pile: each row stands a step in front of the one above, so more rows leave less width for the
// boxes. Shows as many jobs as it can, in as few rows as that takes.
export const CRATE = 208, ROWS = 5;
export function pile(width: number, count: number, step: number): { columns: number; shown: number; rows: number } {
  let best = { columns: 1, shown: 0, rows: 1 };
  for (let rows = 1; rows <= ROWS; rows++) {
    const columns = Math.max(1, Math.floor((width - rows * step) / (CRATE + step)));
    const shown = Math.min(count, columns * rows);
    if (shown > best.shown) best = { columns, shown, rows: Math.ceil(shown / columns) };
  }
  return best;
}

// What hail can say for sure about how a job ended. Never more than it knows.
export function verdict(job: Opened, agent: Agent | undefined): string {
  const asked = job.lines.filter((l) => l.kind === "ask").at(-1);
  const who = job.target || "the agent";
  const answered = job.lines.some((l) => l.kind === "reply" && l.id > (asked?.id ?? 0));
  switch (job.state) {
    case "running":
      return `${who} is working. The job goes on if you close this page: type hail to come back to it.`;
    case "done":
      if (asked?.expect) return `The file is there, written during this job: ${asked.expect}. What is in it is yours to judge.`;
      if (asked?.mode === "advice") return "Answered. It was asked for advice, not to change anything.";
      return agent?.always_checked ? "Answered." : "Answered. This is the agent’s word: you gave hail no file to look for.";
    case "failed":
      return `${job.note || "It did not work."}${answered ? "\nIts answer is kept below." : ""}`;
    case "uncertain":
      return `${job.note || "No answer came back."}\nPart of the work may be done. Look at it before you send this again.`;
    default:
      return "";
  }
}

// What to say aloud when the page has moved: the jobs that were working and no longer are.
export function ended(before: Job[], after: Job[]): string {
  const were = new Set(before.filter((j) => j.state === "running").map((j) => j.thread));
  return after.filter((j) => were.has(j.thread) && j.state !== "running").map((j) => `${WORDS[j.state]}: ${j.title}`).join(". ");
}

// What went wrong comes first: a long list must not hide it.
export const wrongFirst = (plans: Plan[]): Plan[] => [...plans.filter((p) => p.problem), ...plans.filter((p) => !p.problem)];

// hail's own words on the first line, then what a check printed: that part comes from the agent's work.
export function problem(plan: Plan): { what: string; printed: string } {
  const [first = "", ...rest] = plan.problem.split("\n");
  return { what: first && first[0]!.toUpperCase() + first.slice(1) + ".", printed: rest.join("\n") };
}

export function news(jobs: Job[]): string {
  const n = jobs.filter((j) => j.unread && j.state !== "running").length;
  return n ? `(${n}) hail` : "hail";
}

// The same message sent twice must be one job: its name only changes when the message does.
// `keep` lets the name outlive the page: a message whose answer got lost may be sent again after a reload.
type Keep = { read: () => string | null; write: (text: string) => void };
export function naming(keep?: Keep, random: () => string = () => crypto.randomUUID()): { of: (what: object) => string; done: () => void } {
  const none = { what: "", name: "" };
  let last = none;
  try { last = { ...none, ...JSON.parse(keep?.read() ?? "{}") }; } catch { /* unreadable: a new name */ }
  const set = (next: typeof none) => { last = next; keep?.write(JSON.stringify(next)); };
  return {
    of(what) {
      const now = JSON.stringify(what);
      if (now !== last.what) set({ what: now, name: `page-${random()}` });
      return last.name;
    },
    done: () => set(none),
  };
}

export const EMPTY: Draft = { agent: "", message: "", expect: "", advice: false };

// Who a new job goes to: the one chosen if it is still there, else the one used last.
export function chosen(draft: Draft, agents: Agent[], first: string): Agent | undefined {
  return agents.find((a) => a.name === draft.agent) ?? agents.find((a) => a.name === first) ?? agents[0];
}
