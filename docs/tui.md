# Keyboard screen: `hail tui`

`uv tool install 'hail-agent[tui]'` adds [Textual](https://textual.textualize.io) (hail itself stays dependency-free), then `hail tui`:

![hail tui: the threads, the open one with its answer, and the box to write to an agent at the bottom](https://raw.githubusercontent.com/kerneldottoday/hail/main/docs/tui.gif)

It opens on a box at the bottom. Type, press enter: the message goes to the agent named on the box, as a background task, so the screen never waits. The thread shows up above at once, and so does its answer:

| mark | the thread |
| --- | --- |
| `⟳` | is waiting for an answer |
| `✓` | was answered |
| `✗` | failed (the agent, a missing file, a check, a refusal) |
| `?` | is uncertain: no answer came back, the work may have been done |

- arrows move, `enter` opens, `esc` goes back, `tab` changes zone. The bottom line gives the keys that matter where you are, `?` (or `F1`) gives them all;
- in an open thread the box is for your reply, to the agent you asked last in it; the arrows scroll;
- in an open thread, drag the mouse to select text and `ctrl+c` to copy it: a long command comes out in one piece, even when the screen folded it. Elsewhere on the screen, `shift` + drag is the selection of your terminal itself, in the terminals that have it (Windows Terminal, most Linux ones);
- the left column picks an agent (its threads, and who the box writes to), what is running, or what is to check (failed or uncertain in the last 7 days). To write to another agent without leaving your place, start with `@`: the list of your agents opens, letters narrow it, the arrows choose, `enter` writes the name;
- a green `●` in front of a thread: an agent wrote there since you last looked. Next to an agent: green when it can be reached, red when not, `○` before the first check. That check runs in the background once a minute and only looks for the program, locally or over SSH; the agent is never sent a message (`hail doctor` also tells whether it answered last time);
- `/` searches every thread in the journal (ids and message text, ASCII case ignored; the 900 most recent matches), `s` stops or resumes a thread, `a` shows the agents in detail: read-only mode, today's calls against `max_calls_per_day`;
- the colours are the sixteen of your terminal, on its own background: change its theme and the screen follows;
- what an agent wrote is shown as plain text, never as markup, and indented under its name, so it cannot pass for one of your messages. It stays untrusted data.

The demo above runs on a made-up journal: `vhs docs/demo/tui.tape` records it again.

It reads the journal and the agents file (once, at start: restart it after `hail add`), and checks that each agent's program is there; no account, no server, works over SSH on the VPS. An agent cannot run it under `cli_access = read`.
