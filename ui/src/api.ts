import type { Found, Health, Listed, Nearby, Opened, Page, Plan, Report, Written } from "./types.ts";

export class Stopped extends Error {}
const STORE = "hail-key";
const WAITS = [300, 900]; // ms before asking again: a busy computer can miss a beat
const sleep = (ms: number) => new Promise<void>((ok) => setTimeout(ok, ms));

// The key comes after the "#", is kept for this tab only, and leaves the address bar at once.
// The browser hail starts gets a ticket instead, changed for the key once: a command line can be read by others.
export async function takeKey(): Promise<"in" | "used" | "none"> {
  const given = new URLSearchParams(location.hash.slice(1));
  const ticket = given.get("ticket");
  let key = given.get("key");
  if (key || ticket) history.replaceState(null, "", location.pathname);
  if (ticket) {
    const reply = await fetch("/api/enter", { method: "POST", body: ticket }).catch(() => null);
    if (!reply?.ok) return "used";
    key = ((await reply.json()) as { key: string }).key;
  }
  key ??= sessionStorage.getItem(STORE) ? null : await fromAnotherTab();
  if (key) sessionStorage.setItem(STORE, key);
  shareKey();
  return sessionStorage.getItem(STORE) ? "in" : "none";
}

// A job opened in a new tab: the tab it comes from hands the key over. Only pages of this very address can hear.
const tabs = new BroadcastChannel("hail");
function shareKey() {
  tabs.addEventListener("message", (e) => { if (e.data === "key?") tabs.postMessage({ key: sessionStorage.getItem(STORE) }); });
}
function fromAnotherTab(): Promise<string | null> {
  return new Promise((ok) => {
    tabs.addEventListener("message", (e) => { if (e.data?.key) ok(String(e.data.key)); });
    tabs.postMessage("key?");
    setTimeout(() => ok(null), 400);
  });
}

async function call<T>(path: string, body?: object, twice = !body): Promise<T> {
  const headers = { "X-Hail-Key": sessionStorage.getItem(STORE) ?? "", ...(body && { "Content-Type": "application/json" }) };
  for (let i = 0; ; i++) {
    let reply: Response, told: T & { error?: string };
    try {
      reply = await fetch(`/api/${path}`, { method: body ? "POST" : "GET", headers, ...(body && { body: JSON.stringify(body) }) });
      told = await reply.json();
    } catch {
      const wait = WAITS[i];
      if (!twice || wait === undefined) throw new Stopped("hail does not answer: is its window still open in the terminal?");
      await sleep(wait);
      continue;
    }
    if (!reply.ok) throw new Error(told.error ?? "bad request");
    return told;
  }
}

const q = (name: string, params: Record<string, string>) => `${name}?${new URLSearchParams(params)}`;
type Sent = { thread: string; task: string };

export const api = {
  stamp: () => call<{ stamp: string }>("stamp"),
  state: (find: string) => call<Page>(q("state", { find })),
  job: (thread: string) => call<Opened>(q("job", { thread })),
  markdown: (thread: string) => call<{ text: string }>(q("export", { thread })),
  // named by the page (ref): asked twice, it runs once
  send: (what: { agent: string; message: string; expect: string; mode: string; thread: string; ref: string }) => call<Sent>("send", what, true),
  again: (thread: string, ref: string) => call<Sent>("again", { thread, ref }),
  file: (thread: string) => call<Written>("file", { thread }, true),
  close: (thread: string, yes: boolean) => call<object>("close", { thread, yes }, true),
  health: (agent: string, ask: boolean) => call<Health>("health", { agent, ask }, !ask),
  nearby: () => call<Nearby>("nearby"),
  look: (host: string) => call<{ found: Found[] }>("look", { host }, true),
  add: (what: object) => call<Page>("add", what),
  remove: (agent: string) => call<Page>("remove", { agent }),
  inbox: () => call<Listed<Report>>("inbox"),
  planned: () => call<Listed<Plan>>("planned"),
  read: (agent: string, id: string) => call<{ text: string }>("read", { agent, id }, true),
  clear: () => call<Listed<Report>>("clear", {}, true),
};

export const said = (e: unknown) => (e instanceof Error ? e.message : String(e));
