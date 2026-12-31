import assert from "node:assert/strict";
import { test } from "node:test";
import { ago, chosen, CRATE, EMPTY, ended, naming, news, pile, problem, route, verdict, visible, wrongFirst } from "../src/logic.ts";
import type { Agent, Job, Line, Opened, Plan } from "../src/types.ts";

const job = (part: Partial<Job>): Job => ({ thread: "t-1", title: "x", agents: ["hermes"], state: "done", last_ts: 0, stopped: false, note: "", unread: false, to_check: false, ...part });
const line = (part: Partial<Line>): Line => ({ id: 1, ts: 0, kind: "ask", who: "you", mode: "action", text: "do it", untrusted: false, expect: "", ...part });
const opened = (part: Partial<Opened>): Opened => ({ thread: "t-1", state: "done", note: "", stopped: false, lines: [line({})], target: "hermes", task: null, can_repeat: true, file: "", ...part });
const agent = (name: string, part: Partial<Agent> = {}) => ({ name, always_checked: false, ...part }) as Agent;

test("a time is said the way people say it", () => {
  const now = 1_000_000;
  assert.equal(ago(now + 5, now), "just now");
  assert.equal(ago(now - 90, now), "2 min ago");
  assert.equal(ago(now - 7200, now), "2 h ago");
  assert.equal(ago(now - 86400, now), "1 day ago");
  assert.match(ago(now - 40 * 86400, now), /1969|1970/);
});

test("an address the page did not write opens the list, never a broken job", () => {
  assert.deepEqual(route("#job/t-1"), { page: "jobs", job: "t-1" });
  assert.deepEqual(route("#job/../../x"), { page: "jobs", job: "" });
  assert.deepEqual(route("#job/%3Cimg%3E"), { page: "jobs", job: "" });
  assert.deepEqual(route("#agents"), { page: "agents", job: "" });
  assert.deepEqual(route(""), { page: "jobs", job: "" });
});

test("the pile never leaves the width it was given, and shows what it says", () => {
  for (const step of [18, 30]) for (let width = 200; width < 2600; width += 7) for (const count of [0, 1, 2, 5, 7, 12, 60]) {
    const { columns, shown, rows } = pile(width, count, step);
    assert.ok(shown <= count && shown <= columns * rows, `${width} ${count}`);
    assert.ok(count === 0 || shown > 0);
    if (columns > 1) assert.ok(columns * (CRATE + step) + rows * step <= width + step, `${width} ${count}`);
  }
});

test("only what fits the filter is shown", () => {
  const all = [job({ thread: "a", state: "running" }), job({ thread: "b", to_check: true, agents: ["codex"] }), job({ thread: "c", unread: true })];
  const names = (...args: [Parameters<typeof visible>[1], string]) => visible(all, ...args).map((j) => j.thread).join("");
  assert.equal(names("all", ""), "abc");
  assert.equal(names("running", ""), "a");
  assert.equal(names("check", ""), "b");
  assert.equal(names("unread", ""), "c");
  assert.equal(names("all", "codex"), "b");
  assert.equal(visible(all, "unread", "", "a").map((j) => j.thread).join(""), "ac"); // the open one stays
});

test("hail never claims a check it did not do", () => {
  assert.match(verdict(opened({}), agent("hermes")), /agent’s word/);
  assert.doesNotMatch(verdict(opened({}), agent("hermes", { always_checked: true })), /agent’s word/);
  assert.match(verdict(opened({ lines: [line({ expect: "~/a.md" })] }), agent("hermes")), /~\/a\.md/);
  assert.match(verdict(opened({ lines: [line({ mode: "advice" })] }), undefined), /advice/);
  // what counts is the last thing asked, not a file named earlier
  assert.match(verdict(opened({ lines: [line({ expect: "~/a.md" }), line({ id: 5 })] }), agent("hermes")), /agent’s word/);
});

test("a failure gives its reason, and says whether the answer was kept", () => {
  const failed = { state: "failed" as const, note: "a.md is missing" };
  assert.match(verdict(opened({ ...failed, lines: [line({}), line({ id: 2, kind: "reply" })] }), undefined), /a\.md is missing[^]*kept/);
  assert.doesNotMatch(verdict(opened(failed), undefined), /kept/);
  assert.match(verdict(opened({ state: "uncertain", note: "lost" }), undefined), /Look at it before/);
});

test("the tab counts results, not jobs still working", () => {
  assert.equal(news([job({ unread: true }), job({ unread: true, state: "running" })]), "(1) hail");
  assert.equal(news([job({})]), "hail");
});

test("a job that ends is said, one that starts or was already over is not", () => {
  const before = [job({ thread: "a", state: "running" }), job({ thread: "b" }), job({ thread: "c", state: "running" })];
  const after = [job({ thread: "a", state: "failed", title: "Prices" }), job({ thread: "b" }), job({ thread: "c", state: "running" }), job({ thread: "d" })];
  assert.equal(ended(before, after), "Failed: Prices");
});

test("one message keeps one name until it is sent or changed", () => {
  let n = 0;
  const names = naming(undefined, () => String(++n));
  const first = names.of({ message: "a" });
  assert.equal(names.of({ message: "a" }), first);
  assert.notEqual(names.of({ message: "b" }), first);
  const again = names.of({ message: "a" });
  names.done();
  assert.notEqual(names.of({ message: "a" }), again);
});

test("a message whose answer got lost keeps its name over a reload", () => {
  let kept: string | null = null;
  const keep = { read: () => kept, write: (text: string) => { kept = text; } };
  const before = naming(keep).of({ message: "a" });
  assert.equal(naming(keep).of({ message: "a" }), before);
  const sent = naming(keep);
  sent.done();
  assert.notEqual(naming(keep).of({ message: "a" }), before);
  kept = "{broken";
  assert.match(naming(keep).of({ message: "a" }), /^page-/);
});

test("a job goes to the agent chosen, else the last one used, else the first", () => {
  const all = [agent("a"), agent("b"), agent("c")];
  assert.equal(chosen({ ...EMPTY, agent: "c" }, all, "b")?.name, "c");
  assert.equal(chosen({ ...EMPTY, agent: "gone" }, all, "b")?.name, "b");
  assert.equal(chosen(EMPTY, all, "")?.name, "a");
  assert.equal(chosen(EMPTY, [], ""), undefined);
});

test("a job that went wrong is seen first, with what hail says apart from what was printed", () => {
  const plan = (id: string, trouble = "") => ({ id, problem: trouble }) as Plan;
  const all = [plan("a"), plan("b", "its last run failed"), plan("c"), plan("d", "the check 'terms' failed (exit 1)\n4: Jane\n9: Joe")];
  assert.equal(wrongFirst(all).map((p) => p.id).join(""), "bdac");
  assert.deepEqual(problem(all[1]!), { what: "Its last run failed.", printed: "" });
  assert.deepEqual(problem(all[3]!), { what: "The check 'terms' failed (exit 1).", printed: "4: Jane\n9: Joe" });
  assert.deepEqual(problem(all[0]!), { what: "", printed: "" });
});
