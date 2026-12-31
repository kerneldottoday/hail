export type State = "running" | "done" | "failed" | "uncertain" | "idle";

export type Job = {
  thread: string;
  title: string;
  agents: string[];
  state: State;
  last_ts: number;
  stopped: boolean;
  note: string;
  unread: boolean;
  to_check: boolean;
};

export type Line = {
  id: number;
  ts: number;
  kind: "ask" | "reply" | "error" | "uncertain" | "refused" | "human" | "council";
  who: string;
  mode: string;
  text: string;
  untrusted: boolean;
  expect: string;
};

export type Opened = {
  thread: string;
  state: State;
  note: string;
  stopped: boolean;
  lines: Line[];
  target: string;
  task: { id: string; status: string; error: string } | null;
  can_repeat: boolean;
  file: string; // the name of the file it wrote, when there is one to show
};

export type Written = { name: string; path: string; text: string | null; cut: boolean };

export type Agent = {
  name: string;
  preset: string;
  label: string;
  description: string;
  host: string;
  aliases: string[];
  skills: string[];
  cost: string;
  advice_enforced: boolean;
  can_expect: boolean;
  checks: { name: string; file: string }[];
  always_checked: boolean;
  calls_today: number;
  daily_cap: number | null;
  max_chars: number;
  task_minutes: number;
};

export type Page = {
  version: string;
  stamp: string;
  wrong: string;
  agents: Agent[];
  jobs: Job[];
  cut: boolean;
  first: string;
  feeds: boolean;
  machine: string;
  file: string;
  folder: string;
};

export type Health = { state: "ok" | "new" | "doubt" | "fail"; detail: string; last: number | null; problem: string };
export type Found = { preset: string; label: string; name: string; bin: string; host: string };
export type Nearby = { here: Found[]; hosts: string[]; presets: { preset: string; label: string }[] };
export type Report = { agent: string; id: string; from: string; ts: number; preview: string; seen: boolean };
export type Plan = { agent: string; id: string; name: string; schedule: string; next: number; last: number; last_status: string; active: boolean; state: string; problem: string };
export type Listed<T> = { items: T[]; errors: string[] };
export type Asked<T> = { data?: Listed<T>; wrong?: string };
export type Draft = { agent: string; message: string; expect: string; advice: boolean };
