import { useEffect, useState } from "preact/hooks";
import { api, said } from "../api.ts";
import type { Found, Nearby, Page } from "../types.ts";

type Props = { page: Page; added: (page: Page, name: string) => void };

// Adding an agent without opening a file: what is installed here, what is on a server, or by hand.
export function FindAgents({ page, added }: Props) {
  const [near, setNear] = useState<Nearby | null>(null);
  const [wrong, setWrong] = useState("");
  const known = page.agents.map((a) => a.name).join();
  useEffect(() => { api.nearby().then(setNear, (e) => setWrong(said(e))); }, [known]);
  if (wrong) return <p class="wrong" role="alert">{wrong}</p>;
  if (!near) return <p class="soft">Looking at this computer…</p>;
  return (
    <>
      <section class="panel">
        <h2>On this computer</h2>
        {near.here.length ? <Rows found={near.here} added={added} /> : <p class="soft">{page.agents.length ? "Nothing new installed here." : "hail knows Claude Code, Codex, Hermes, OpenClaw, OpenCode, goose, Ollama and others. None of them is installed here."}</p>}
      </section>
      <Server hosts={near.hosts} known={known} added={added} />
      <ByHand near={near} added={added} />
    </>
  );
}

function Rows({ found, added }: { found: Found[]; added: Props["added"] }) {
  return <ul class="rows">{found.map((f) => <Row key={`${f.host}-${f.preset}`} found={f} added={added} />)}</ul>;
}

function Row({ found, added }: { found: Found; added: Props["added"] }) {
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState("");
  const add = async () => {
    setBusy(true);
    try {
      added(await api.add(found), found.name);
    } catch (e) {
      setWrong(said(e));
    }
    setBusy(false);
  };
  return (
    <li>
      <span>{found.label}{found.name !== found.preset && <small> as {found.name}</small>}</span>
      <button class="button" disabled={busy} onClick={() => void add()} aria-label={`Add ${found.label}`}>Add</button>
      {wrong && <p class="wrong" role="alert">{wrong}</p>}
    </li>
  );
}

function Server({ hosts, known, added }: { hosts: string[]; known: string; added: Props["added"] }) {
  const [host, setHost] = useState("");
  const [state, setState] = useState<{ busy?: boolean; wrong?: string; found?: Found[]; at?: string }>({});
  const look = async (at: string) => {
    setState({ busy: true, at });
    try {
      setState({ ...(await api.look(at)), at });
    } catch (e) {
      setState({ wrong: said(e), at });
    }
  };
  useEffect(() => { if (state.found && state.at) void look(state.at); }, [known]);
  return (
    <section class="panel">
      <h2>On a server</h2>
      <form class="row" onSubmit={(e) => { e.preventDefault(); if (host.trim()) void look(host.trim()); }}>
        <input type="text" list="hosts" value={host} placeholder="my-server" aria-label="Server, as you write it after ssh" spellcheck={false} autocapitalize="off" onInput={(e) => setHost(e.currentTarget.value)} />
        <datalist id="hosts">{hosts.map((h) => <option key={h} value={h} />)}</datalist>
        <button class="button" disabled={state.busy || !host.trim()}>{state.busy ? "Looking…" : "Look"}</button>
      </form>
      <small>As you write it after ssh. hail only lists the agents installed there, it starts none of them.</small>
      {state.wrong && <p class="wrong" role="alert">{state.wrong}</p>}
      {state.found && (state.found.length ? <Rows found={state.found} added={added} /> : <p role="status">Nothing new on {state.at}.</p>)}
    </section>
  );
}

function ByHand({ near, added }: { near: Nearby; added: Props["added"] }) {
  const [f, setF] = useState({ name: "", preset: "command", host: "", command: "", bin: "", model: "", agent_id: "" });
  const [wrong, setWrong] = useState("");
  const field = (key: keyof typeof f, label: string, hint = "") => (
    <label>{label}<input type="text" value={f[key]} placeholder={hint} spellcheck={false} autocomplete="off" onInput={(e) => setF({ ...f, [key]: e.currentTarget.value })} /></label>
  );
  const add = async () => {
    try {
      added(await api.add(f), f.name.trim().toLowerCase());
      setF({ ...f, name: "", command: "", bin: "", model: "", agent_id: "" });
      setWrong("");
    } catch (e) {
      setWrong(said(e));
    }
  };
  return (
    <details class="panel">
      <summary><h2>By hand</h2></summary>
      <form class="fields" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <label>Kind<select value={f.preset} onChange={(e) => setF({ ...f, preset: e.currentTarget.value })}>{near.presets.map((p) => <option key={p.preset} value={p.preset}>{p.label}</option>)}</select></label>
        {field("name", "Name you will call it by", "reviewer")}
        {field("host", "Server (empty: this computer)", "my-server")}
        {f.preset === "command" ? field("command", "Command, which reads the message on its input", "my-agent --stdin") : field("bin", "Program, if it is not found alone", "~/.local/bin/…")}
        {f.preset === "ollama" && field("model", "Model", "llama3.2")}
        {f.preset === "openclaw" && field("agent_id", "Agent inside OpenClaw", "main")}
        <button class="button" disabled={!f.name.trim()}>Add</button>
        {wrong && <p class="wrong" role="alert">{wrong}</p>}
      </form>
    </details>
  );
}
