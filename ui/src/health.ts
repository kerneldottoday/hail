// Is each agent there? Asked a few at a time: a browser only opens six connections, and a server can be slow.
import { api, said } from "./api.ts";
import type { Health } from "./types.ts";

const AT_ONCE = 3, FRESH = 5 * 60_000;
export type Known = Record<string, { health?: Health; busy: "" | "look" | "test"; at: number; mark: string }>;

export function doctor(show: (known: Known) => void) {
  let known: Known = {};
  let working = 0;
  const waiting: (() => Promise<void>)[] = [];
  const put = (name: string, change: Partial<Known[string]>) => {
    known = { ...known, [name]: { busy: "", at: 0, mark: "", ...known[name], ...change } };
    show(known);
  };
  const next = () => {
    const task = working < AT_ONCE ? waiting.shift() : undefined;
    if (!task) return;
    working += 1;
    void task().finally(() => { working -= 1; next(); });
    next();
  };
  const examine = (name: string, ask: boolean) => {
    if (known[name]?.busy) return;
    put(name, { busy: ask ? "test" : "look" });
    waiting.push(async () => {
      try {
        put(name, { health: await api.health(name, ask), busy: "", at: Date.now() });
      } catch (e) {
        put(name, { health: { state: "fail", detail: said(e), last: null, problem: "" }, busy: "", at: Date.now() });
      }
    });
    next();
  };
  return {
    test: (name: string) => examine(name, true),
    // `mark` moves when the agent has worked since: what was known about it is then out of date.
    look: (agents: { name: string; mark: string }[], again: boolean) => {
      for (const { name, mark } of agents) {
        const was = known[name];
        if (was && !(again && (was.mark !== mark || Date.now() - was.at > FRESH))) continue;
        if (was?.busy) continue;
        examine(name, false);
        put(name, { mark });
      }
    },
    forget: (name: string) => { const { [name]: _, ...rest } = known; known = rest; show(known); },
  };
}
