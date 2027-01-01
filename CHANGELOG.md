# Changelog

All notable changes to hail. Versions follow [semantic versioning](https://semver.org); since 1.0, the commands, `--json` fields, exit codes and settings documented in the README only change in a way that breaks yours with a new major version.

## 1.1.1 - 2027-01-01

### Fixed

- On a phone, the page cut the name of a scheduled job in the middle of a word, down to one letter per line

## 1.1.0 - 2027-01-01

### Added

- hail watches the work agents do on their own schedule. `hail jobs`, the page and the `hail_jobs` tool say when a job did not start, failed, or says "ok" without having written its report. A scheduler that has stopped still shows the "ok" of its last run
- With the Claude Code plugin, a session that starts is told about it: at most one look an hour, each new trouble once (again a week later if it lasts), never in the agent's words. `watch = false` leaves an agent out
- A check can be written for the report of a scheduled job: `{ job = "Weekly*", run = "..." }`
- The file promised with `--expect` comes back: hail copies it from the server to `~/.hail/files/<thread>/`, and `hail`, `hail status`, `--json` (`file`) and the MCP tools say where it is
- The page opens that file, and shows first the scheduled jobs that went wrong

### Fixed

- `hail send --help` started a background task, which failed. `--help` after any command or agent now prints the help and sends nothing
- `hail send` without an agent, or to one that does not exist, is refused at once (exit 2 or 5), not by a task that fails a moment later

### Security

- A message that ends with the words hail adds for `--expect` is refused: the page would have taken it for a file you asked for

## 1.0.0 - 2026-12-25

### Added

- `hail` alone opens a page in your browser. Every job is a box, and its colour says how it ended: working, done, failed, uncertain. Write a job, follow it, answer, send it again, search all of them, keep one as Markdown
- The page adds and removes agents without opening a file: those installed on this computer, those on a server you reach over SSH, or any command. It says which ones answer, and why another does not
- The page shows the inbox: what your agents delivered on their own, and what they have planned
- `hail open [--port N] [--no-browser]`: the same with options. On a server reached over SSH, it prints the line that brings the page to your own computer
- `uvx hail-agent` runs hail without installing it

### Changed

- In a script, a pipe or an agent, `hail` alone still prints its help. Only a person in a terminal gets the page
- `open` is now a command: an agent can no longer be called that. If one of yours is, rename it in the agents file
- `hail <agent>` writes the answer in the journal once the promised file and the checks have been looked at, not before

### Fixed

- `hail add` could break the agents file when the name was already the alias of another agent. The new file is now read back before it replaces the old one
- `hail jobs` left out the jobs of a `feed_command` that does not say whether they are enabled

- A job was shown as answered while hail was still checking its file or running its checks, and stayed so when its worker died in the middle
- Two agents added at the same moment: one of them could be lost

### Security

- The page listens on 127.0.0.1 only, while its terminal is open. It needs a key made at each start, which leaves the address bar at once, and it refuses requests sent by any other site
- What an agent wrote is shown as plain text, never as HTML

## 0.12.0 - 2026-12-20

### Added

- `hail tui`: type `@` and the list of your agents opens above the line; letters narrow it, the arrows choose, `enter` or `tab` writes the name, `esc` closes it
- `hail tui`: select text in an open thread with the mouse, `ctrl+c` copies it as it was written: a command the screen had to fold comes out in one piece, without the indent
- `hail tui`: the logo, dim, in the empty space behind the threads

### Changed

- `hail tui`: the box to write in is at the bottom, the threads above it; `↑` goes from one to the other
- `hail tui` takes the colours and the background of your terminal, light or dark, in place of its own (the `tui` extra now needs Textual 8.2.5 or later)

### Documentation

- The film on the front page shows the new screen

## 0.11.0 - 2026-12-20

### Changed

- `hail tui` is a new, simpler screen: it opens on a box, type and press enter to write to an agent; the threads are below with where each one stands (running, answered, failed, uncertain), and the keys that matter are always at the bottom. The former keys still work, except `2` (the thread now takes the place of the list) and the first word as the agent's name, which is now `@name`

### Fixed

- `hail tui`: a thread whose background worker died no longer looks busy until the time limit, and it says why
- `hail tui`: a message that could not go stays in the box, and quitting warns once about one that was not sent
- `hail tui`: old threads no longer come back as unread after a search

## 0.10.1 - 2026-12-20

### Fixed

- Windows: a background task no longer opens a window, and closing that window no longer kills the task

## 0.10.0 - 2026-12-20

### Added

- Checks written once in the agents file, run after every matching task: a mistake found once fails the next task that repeats it

### Documentation

- A new 32 s film on the front page, and a fresh recording of the TUI

## 0.9.1 - 2026-12-08

### Added

- Hail doctor --ask [agent]: send a short test and say who answered

### Fixed

- Hail doctor no longer calls an agent ok when its last ask failed

### Documentation

- The README shows what hail is for: the result comes back, or you know why

## 0.9.0 - 2026-12-08

### Added

- The result of a background task always comes back

### Fixed

- A message was sent twice, once as its own history

## 0.8.2 - 2026-12-07

### Fixed

- Long background tasks, and 'uncertain' when no answer came back

## 0.8.1 - 2026-11-10

### Added

- Agent aliases (call pi5claw as piclaw)

## 0.8.0 - 2026-11-09

### Added

- Hail export <thread> [--to <folder>], Markdown with fenced messages
- Tui n new thread, / search, reachability dots, in-progress marks

### Documentation

- Tui keys, export, herdr-core in related projects

## 0.7.0 - 2026-11-03

### Added

- Tele-style hail tui, three numbered panes and a shimmering logo
- Opencode and goose presets, message on stdin

### Documentation

- CHANGELOG generated by git-cliff
- Hail tui demo GIF, README keys; wrap thread text to the pane
- Compare hail with A2A, PAL, Agent Mail and claude-code-mcp

### CI and security

- Pin actions to commit SHAs, least-privilege permissions
- Move actions to Node 24 releases, add Dependabot for pinned actions
- Wait 7 days before Dependabot proposes an action release

## 0.6.1 - 2026-11-03

### Fixed

- Keep an agent's own status line out of its replies

## 0.6.0 - 2026-11-02

### Added

- Idempotent send --ref and [policy] cli_access
- Hail tui, a keyboard screen for threads, replies and agents

## 0.5.0 - 2026-11-02

### Added

- Documented exit codes, --json everywhere, help agents, agy preset

## 0.4.1 - 2026-11-01

### Added

- Pinned SSH keys and a daily cap per agent

### Documentation

- Install from GitHub until the PyPI release
- 45-second explainer at the top of the README
- Install from PyPI (hail-agent)

## 0.4.0 - 2026-10-28

### Added

- Inbox mailbox folder and a clear that sticks
- Advice mode enforced by the agent itself

## 0.3.1 - 2026-10-28

### Added

- Talk to your AI agents locally or over SSH
- Let agents consult each other (v0.2.0)
- Hail jobs and hail inbox (read-only view of agent crons and their reports)
- Journal retention, server-side timeout, codex/gemini/ollama presets

### Fixed

- Validate MCP arguments before loading the config; isolate tests
- Keep the journal owner-only, publish to PyPI

### Documentation

- Note the unrelated Hail genomics package

