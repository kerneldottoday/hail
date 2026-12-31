# hail

![The page of hail: on the left the box where a job is written, on the right the jobs already sent, each one a box coloured by how it ended](https://raw.githubusercontent.com/kerneldottoday/hail/main/docs/page.png)

**Hand a job to any AI agent, on any machine you reach over SSH. The result comes back, or you know why.** One command to reach Hermes, OpenClaw, Claude Code, Codex, Antigravity CLI (`agy`), OpenCode, goose, a local Ollama model or any CLI agent, on this machine or on a server over SSH, from your browser, your terminal, Claude Code or any MCP client.

```bash
uvx hail-agent     # or: uv tool install hail-agent, then: hail
```

A page opens in your browser. It finds the agents installed on your computer, you write what needs doing, and [each job becomes a box whose colour says how it ended](#the-page). Everything on it can also be done from the command line:

```bash
hail hermes "Is the nightly scraper still running? One line."
hail openclaw "Summarise today's inbox in 3 bullets."
echo "Long brief..." | hail reviewer
```

For long jobs, what you get is the outcome, not the agent's word for it:

```bash
hail send hermes --ref prices-today --expect '~/reports/prices.md' "Compare today's prices and write the report."
```

| What goes wrong | What hail tells you |
|---|---|
| the agent says "done" but the file is not there | `failed`, with its answer kept |
| it repeats a mistake you already caught once | `failed`, with the reason, once you wrote a [check](#checks-a-mistake-found-once-is-looked-for-every-time) for it |
| the background worker is killed | `uncertain` at the next look, not "working" for hours |
| the connection drops while the agent works | `uncertain`, with the output so far |
| you send the same job again with the same `--ref` | the same task, not a second run (a `failed` one may be retried) |
| a job an agent runs on its own schedule stops running, while its status still reads "ok" | late since when, in `hail jobs`, on the page and in Claude Code (with the plugin) |
| you close Claude Code before the end | the job goes on, and the next session in that folder is told (with the plugin) |

The first two, in a plain terminal ([how it is recorded](https://github.com/kerneldottoday/hail/blob/main/docs/demo/proof.tape)):

![A terminal: the agent says the report is written, hail answers that the file is missing, then a background worker is killed and hail says the job is uncertain](https://raw.githubusercontent.com/kerneldottoday/hail/main/docs/proof.gif)

No copy-paste between chat windows. No service to deploy, no port open to the network, no runtime dependency (only `tomli` on Python 3.10): hail rides on the SSH access you already have.

## Why

Handing a job to another agent is easy. Knowing how it ended is not. hail was shaped by real jobs that did not come back: a search cut by a timeout, a report announced but never written to its file, a background task shown as "working" long after its worker was dead.

So hail does three things:

- **It brings the result back.** A long job runs in the background, and with the plugin Claude Code is told when it ends, even if you closed the session in between. The file the agent wrote on its server comes back too, as a copy you can open.
- **It checks, instead of taking the agent's word.** With `--expect`, the file must exist on the agent's machine, have content and date from this request. What is in it is yours to judge, and a mistake you found once can become a check that hail runs every time.
- **It says when it does not know.** `uncertain` means "look before you send it again", and sending it again with the same `--ref` does not start it a second time.

It stays small: a thin, auditable bridge (about 8,000 lines of Python, standard library only, and a page that weighs 130 KB) over the SSH access you already have. Your agents can use it too, to consult each other with loop guards and a journal.

| | hail | Agent dashboards | Per-agent MCP bridges |
|---|---|---|---|
| Extra server | none | yes (web app + DB) | yes (HTTP + OAuth) |
| Network exposure | SSH only (the page answers this computer alone) | web UI | agent API exposed |
| Agents | any CLI agent | supported runtimes | one agent each |
| Install | one command | Docker / Node | Docker |

### Related projects

Checked on 9 November 2026. Each one solves a neighbouring problem; pick the one that matches yours.

| Project | What it is | Other machines | Needs | Use it when |
|---|---|---|---|---|
| [A2A](https://github.com/a2aproject/A2A) | an open protocol, with SDKs, for agents that talk over HTTP (JSON-RPC) | yes, each agent is an HTTP service | a server per agent | you build agent services that must interoperate |
| [PAL MCP server](https://github.com/BeehiveInnovations/pal-mcp-server) | an MCP server that gives your CLI agent other models (through their APIs) and `clink` to start other CLI agents as subagents | no, the CLIs run where it runs | model API keys | you want second opinions from many models inside one session (last commit December 2025) |
| [Agent Mail](https://github.com/Dicklesworthstone/mcp_agent_mail_rust) | mailboxes, threads and file reservations for coding agents that work on the same repository, with a TUI and a web UI | through its HTTP server | an HTTP MCP server (Linux, macOS) | several coding agents edit one codebase together |
| [herdr-core](https://github.com/herdrdev/herdr-core) (`hc`) | terminals that stay alive for coding agents: run, attach, take over, agents that start other agents; the [herdr](https://github.com/herdrdev/herdr) TUI and app sit on top | yes, over SSH | `hc` and its background core on every machine | you supervise long interactive agent sessions and want to step into their terminal |
| [claude-code-mcp](https://github.com/steipete/claude-code-mcp) | Claude Code as a one-shot MCP server | no | Node | archived in 2026 |

hail is the small option: agents you already run, on this machine or any machine you reach over SSH, from the shell, an MCP client or Telegram, with no server to deploy and nothing exposed beyond SSH. herdr keeps an agent's terminal running and lets you read its screen; hail sends a message and hands back the answer alone (`--json`, exit codes), which is what another agent needs. They work together: an agent in a herdr pane can consult the others through hail's MCP server.

## The page

Type `hail`. The page opens in your browser and lives as long as the terminal it was started from; jobs already sent go on without it.

- **Jobs.** Choose an agent, write the job, and name the file it must write if there is one. You can close everything: the answer will be there the next time you type `hail`. When it wrote a file, *Open* shows what it says. A failed job gives its reason. An uncertain one asks you to look before it is sent again.
- **Agents.** Add those hail finds on this computer or on a server you reach over SSH, or any command that reads a message. Each card says whether the agent answers, what it may do in advice mode and how often it was called today. *Test* sends one short, real message.
- **Inbox.** What agents that work on a schedule have delivered, and what they have planned. A number next to *Inbox* counts the scheduled jobs that [went wrong](#what-went-wrong).

`hail open --port 8800 --no-browser` chooses the port and leaves the browser alone. On a server, run `hail` over SSH: it prints the `ssh -L` line that brings its page to your computer.

It listens on 127.0.0.1 only, needs a key made at each start, refuses what comes from another site, loads nothing from the internet, and shows what an agent wrote as plain text. Agents cannot open it, and in a script or a pipe `hail` alone prints its help.

## In a terminal, for real

![hail in 32 seconds: an agent says the report is saved, hail finds the file missing; a worker is killed, hail says uncertain; a finished job wakes Claude Code; every thread in one screen](https://raw.githubusercontent.com/kerneldottoday/hail/main/docs/demo.gif)

*What hail prints is real, shortened to fit; the agents are stand-ins.*

## Install

### Solo (any terminal)

```bash
uv tool install hail-agent
# or
pipx install hail-agent
# latest main: uv tool install git+https://github.com/kerneldottoday/hail
```

Python 3.10+. The distribution name `hail-agent` is unrelated to the
[Hail](https://hail.is) genomics library, which also imports as `hail`. Install with
`uv tool` or `pipx` (isolated environments) so the two never collide. Then type `hail` and add your agents on the page, or do it here:

```bash
hail add hermes --preset hermes --host my-vps --set 'bin=~/.local/bin/hermes'
hail doctor
hail hermes "ping, reply OK"
```

### With Claude Code

Paste this into Claude Code:

> Install hail from https://github.com/kerneldottoday/hail following its INSTALL.md, then help me add my agents.

Or install it as a plugin. It teaches Claude when and how to use hail, and it brings results back: Claude sends a long job with `hail send`, carries on or stops, and is woken when the job has ended. If you close the session first, the next one you open in that folder is told. When a session starts, it also learns which [scheduled jobs went wrong](#what-went-wrong). It needs the `hail` command on your PATH:

```
/plugin marketplace add kerneldottoday/hail
/plugin install hail@hail
```

To give Claude (or any MCP client) native tools instead of shell calls:

```bash
claude mcp add hail -- hail mcp
```

## Configure

Agents live in `~/.config/hail/agents.toml` (override with `HAIL_CONFIG`). `hail init` creates a commented template, and `hail add` writes entries for you.

```toml
[agents.hermes]
preset = "hermes"
host = "my-vps"              # an alias from ~/.ssh/config; omit for a local agent
bin = "~/.local/bin/hermes"  # optional, if not on the remote PATH
timeout = 120                # seconds someone waits for an answer (default 180)
task_timeout = 1800          # seconds a background task (hail send) may take (default 1800, at most 5 h)
# max_turns = 40             # hermes preset: tool-calling turns per request (default 8, short for a web search)

[agents.openclaw]
preset = "openclaw"
host = "my-vps"
agent_id = "main"            # session defaults to "hail", kept apart from your real chats
path = ["~/apps/node24/bin"] # extra PATH entries on the remote side

[agents.reviewer]
preset = "claude"            # local Claude Code, print mode

[agents.anything]
preset = "command"
command = "my-agent --stdin" # any program that reads the message on stdin
parser = "json:answer"       # optional: text (default), hermes, json:<key>
```

### Presets

| Preset | Runs | Reply parsing |
|---|---|---|
| `hermes` | `hermes chat -q <msg> -Q --max-turns 8` | strips session id and cost bar |
| `openclaw` | `openclaw agent --agent <id> --session-key hail --message <msg> --json` | `finalAssistantVisibleText` |
| `claude` | `claude -p`, message on stdin | plain text |
| `codex` | `codex exec --skip-git-repo-check -`, message on stdin | plain text (final message) |
| `agy` | `agy -p <msg> --output-format json` (Google Antigravity CLI; the message is an argument, visible in `ps` on that machine) | `response` |
| `gemini` | legacy Gemini CLI, message on stdin (API key only since 18 June 2026: use `agy`) | plain text |
| `opencode` | `opencode run`, message on stdin | plain text |
| `goose` | `goose run --no-session --quiet --instructions -`, message on stdin | plain text |
| `ollama` | `ollama run <model>` (default `llama3.2`), message on stdin | plain text |
| `command` | your command, message on stdin | `text` or `json:<key>` |

In `advice` mode, `claude` runs with `--permission-mode plan`, `codex` with `--sandbox read-only` and `hermes` with read-only toolsets only (`-t web,session_search,vision,hail`: no terminal, files, code, browser or cron; narrow it with `advice_toolsets`, which only accepts read-only toolsets). OpenClaw switches to a read-only agent you define (`advice_agent_id = "advisor"`), and a `command` agent can name its read-only variant (`advice_command = "mybot --read-only"`). `hail list` marks the agents whose advice is only an instruction. `agy --mode plan` only adds a `/plan` prefix to the prompt and Gemini's plan mode switches to auto-approval once the plan is done in headless runs, so hail uses neither: for `agy` and `gemini`, advice is an instruction, not a sandbox. The same goes for `opencode` (its plan agent follows your global permissions, so `"*": "allow"` also opens it up) and `goose` (its chat-only mode is the `GOOSE_MODE` setting, not a flag). An `ollama` model has no tools at all, which makes it a cheap, safe second opinion.

### Paid agents and pinned SSH keys

`max_calls_per_day = 50` caps the asks an agent receives in any rolling 24 hours, all callers and threads together (you included). Set it on agents billed per call: a loop between two agents stops there instead of on your invoice.

The safest way to reach an agent on another machine is an SSH key that can only run one thing. On the server, pin the key in `~/.ssh/authorized_keys`:

```
restrict,from="100.64.0.7",command="/usr/local/bin/ask-advisor" ssh-ed25519 AAAA... hail-from-vps
```

`command=` makes the server ignore what the client asks to run, `restrict` turns off forwarding and terminals, `from=` limits where the key works. The script reads the message on stdin and calls a read-only agent, for example `exec openclaw agent --agent advisor --session-key hail --message "$(head -c 100000)" --json`. On the client, mark the agent:

```toml
[agents.pi]
preset = "openclaw"           # still picks the reply parser
host = "pi-advice"            # Host alias using that key
forced_command = true         # send the message only; the server decides what runs
```

hail then sends nothing but the message, and `hail doctor` tests only the SSH connection (plus how the last ask ended). A stolen key gives the read-only agent and nothing else; with Tailscale, an ACL that opens only port 22 of that machine narrows it further. hail cannot see what the script runs, so the read-only part is yours to check.

### Status lines (`footer`)

Some agents end every answer with their own status line: model, cost, remaining balance. Describe it and hail keeps it out of the reply. You still see it (on stderr, or as `footer` with `--json`), but other agents, MCP callers, the journal, Telegram and background tasks only get the answer, so your costs and balance stay with you.

```toml
[agents.hermes]
preset = "hermes"
host = "my-vps"
footer = '^cost: \$[\d.]+ · balance: '   # matches "cost: $0.025 · balance: $4.49" under each answer
```

`footer` is a regular expression (TOML single quotes keep backslashes as they are), tried with `re.search` on the last lines of the reply only; blank lines in between are skipped and at most 5 lines are taken. Lines over 500 characters are never tried. A pattern that matches an empty line is refused; anchor it anyway, since a loose one (`balance`) would also take the last lines of an answer that happen to match. An answer that is nothing but its footer counts as no answer (exit 6, whatever the agent's own exit code). `hail council` shows each agent's footer on stderr.

### Aliases

Call an agent by the name you actually use. `hail piclaw "..."`, an MCP `hail_ask` with `"agent": "piclaw"`, Telegram `/ask piclaw ...` and `n` in `hail tui` all reach `pi5claw`:

```toml
[agents.pi5claw]
preset = "openclaw"
host = "pi5-agents"
aliases = ["piclaw", "home"]   # up to 8; lowercase, digits, - or _
```

The journal, budgets (`max_calls_per_day`), `[policy]` rules and replies always use the real name, so an alias is never a way around a limit. An alias may not be a command, the agent's own name, another agent's name or another agent's alias. `hail list`, `hail help agents` and the MCP `hail_list` show them, so agents learn the names you use: tell your agent "ask piclaw..." and it knows who you mean.

Every setting that is not a known key (`bin`, `agent_id`, `session`, `max_turns`...) fills the preset template, so presets stay easy to tweak.

## Commands

```
hail                       open the page in your browser (hail open [--port N] [--no-browser])
hail <agent> "message"     ask an agent (or pipe the message on stdin)
    [--json] [--thread T] [--mode advice|action] [--from NAME] [--hop N]
hail ask --skill S "msg"   ask the cheapest agent that has skill S
hail send <agent> "msg"    background task, prints its id
  [--expect FILE]          the task fails unless the agent wrote FILE (also on a plain ask)
    [--ref R]              same R again = the same task, never started twice
hail status <task>         state and result of a background task
hail council --agents a,b [--synth c] "question"   several opinions, one synthesis
hail log [-n N] [--grep X] recent messages between agents
hail threads | thread <id> list threads | show one thread
hail stop | resume <id>    block or reopen a thread
hail telegram test | watch check the Telegram channel | take commands from it
hail jobs [agent] [--all]  what agents have scheduled (next run in UTC + local time), and what went wrong with it
hail inbox [agent] [--all] what agents delivered since you last looked
hail inbox read <agent> <id> | clear [agent]
hail prune --days N        delete journal entries older than N days
hail export <thread> [--to <folder>]   the thread as Markdown (stdout, or <folder>/<thread>.md)
hail tui                   threads, replies and agents on one keyboard screen (extra: tui)
hail list                  configured agents (with skills and cost)
hail help agents           manual for an AI agent: --json, exit codes, the agents configured here
hail add <name> --preset <p> [--host <alias>] [--command <cmd>] [--set key=value]
hail doctor [agent]        is it there, and did it answer last time? (sends nothing, costs nothing)
hail doctor --ask [agent]  send each one a short test now (one real call per agent)
hail mcp                   MCP server over stdio
```

### For scripts and agents: `--json` and exit codes

`--json` works on `list`, `doctor`, ask, `send`, `status`, `council`, `log`, `threads`, `thread`, `jobs` and `inbox`. One object per line (lists oldest first), snake_case fields, times in UTC (`2026-11-02T14:05:00Z`), fields that do not apply are left out. An ask returns `{"agent", "reply", "ok", "thread", "hop"}`, plus `file` when a copy of the promised file came back (`file_problem` when it could not be copied). When a command fails, stdout stays empty and stderr says why, except for exit 4 and a file hail could not check: the agent did answer, so its reply is printed, with `"ok": false`.

| Code | Meaning | What to do |
|---|---|---|
| 0 | ok | |
| 1 | other error | read stderr |
| 2 | usage | fix the command line |
| 3 | config | no agents file or invalid (`hail init`) |
| 4 | the agent answered with an error | its reply is still printed |
| 5 | no such agent, skill, task or thread | `hail list` |
| 6 | the agent could not run or returned nothing | retrying will not help |
| 7 | refused by a guard rail (policy, hops, thread budget, stopped thread) | do not retry |
| 75 | temporary: timeout, SSH unreachable, rate limit, daily cap | retry later, not in a loop |

`hail send --ref R` (MCP: `ref`) makes retries safe: sending the same request with the same ref returns the task it already started (`"reused": true`) instead of starting a second one. A ref used for a different request exits 2. Once that task has failed, the same ref starts a new attempt of the same request; an `uncertain` task is not started again (look at what was done, then use a new ref). Refs are shared by all callers and freed when `prune` deletes their task. A background task runs at most once, even if its worker is started twice.

**A task never stays "working" after its worker died.** The worker holds a file lock (`~/.hail/live/`) that the system frees when it dies, so the next look at the task (`hail status`, another `send`, the plugin) records it as `uncertain` at once. A task nobody picked up within a minute is `failed`: nothing was sent.

**`--expect FILE` checks the work, not the answer.** Once the agent has answered, hail looks for the file on the agent's machine (over SSH for a remote one): it must exist, have content and date from this request. Otherwise the task is `failed` (exit 4) and the answer is kept; if hail could not look, it is `uncertain` (exit 75). Action mode only, not with `forced_command`. An agent allowed to ask for actions can use it too, and so learn whether a given file exists for your account. For a remote agent give a full path, in quotes: `--expect '~/reports/today.md'`.

**The file comes back.** Once it is there, hail copies it from the server to `~/.hail/files/<thread>/`, and `hail`, `hail status`, `--json` (`file`), the MCP tools and the page say where. The page never shows a file that was written before or after that job. The copy is made even when one of your checks refuses the file: that is when you want to read it. It is readable by you only on Linux and macOS, at most 20 MB, and hail never runs it. A copy that does not work never fails the job, hail only says why. Asked again in the same thread, the same file replaces the earlier copy.

### Checks: a mistake found once is looked for every time

`--expect` proves that a file was written, not that its content is right. When you find a mistake in a result, write the command that would have caught it in the agents file, once. hail then runs it after every task of that kind, and nobody has to remember it:

```toml
[agents.hermes]
preset = "hermes"
host = "my-vps"
check_timeout = 120     # seconds for all the checks of one request together (default 120, at most 1800)

[agents.hermes.checks]
# each time hermes must write such a file: it once listed officials whose term had ended
old-term = { file = "officials*.md", run = '! grep -n "2020-2026" "$HAIL_FILE"' }
mayor = { file = "officials*.md", run = 'grep -q "Jane Doe" "$HAIL_FILE" || { echo "the new mayor is missing"; exit 1; }' }
# after every request in action mode, with or without a file
tests = "cd ~/app && pytest -q"
# the report of a job hermes runs on its own schedule (see "What went wrong")
sources = { job = "Weekly*", run = 'grep -q "http" "$HAIL_FILE"' }
```

- **Which tasks.** `file` is matched against the name of the `--expect` file (`*` and `?` work, case and folder do not count). A check without `file` runs after every request to that agent in action mode, even a short question, so keep those quick. Nothing is checked in advice mode. A request sent without `--expect` promises no file, so the `file` checks do not apply to it. `job` is matched against the name of a scheduled job: such a check never runs after a request.
- **The verdict is the exit code.** 0 passes. Anything else fails the task (exit 4): the answer is kept, and the end of what the check printed is the reason, so let it print one. A check that is not found, cannot start, takes too long or loses its connection proves nothing: the task is `uncertain` (exit 75). On Windows, `cmd.exe` answers 1 for a command that does not exist, so there it counts as a failure. All the failures are told at once.
- **Where.** On the agent's machine, as the user hail connects with: from the home folder over SSH, from the current folder for a local agent. `$HAIL_FILE` is the file (keep the quotes; `%HAIL_FILE%` for a local agent on Windows, where `cmd.exe` runs the check: write it in its syntax, it has no `!`). One line each; put a longer one in a script.
- **Who decides.** Only you, in the agents file. No option and no MCP argument adds, names or skips a check, and hail never shows the commands to an agent that calls it. This is not a sandbox: on its own machine, an agent that wants to cheat can change the scripts a check calls.
- **What it printed** is shortened to its last 1,500 characters, with the secrets hail recognises masked, and marked untrusted: agents that called hail read it too.
- **`--ref`** names the request, not the checks of the day: a `completed` task is not judged again when you add a check, a `failed` one sent again with the same ref is judged by the checks you have now.

A check catches a mistake you have already seen, not a new one.

When SSH fails before a session opens (exit 255 in under 15 s, nothing printed, and ssh reports a refused, unreachable or unresolved host), hail retries once after 2 s. A connection dropped after login is not retried, since the agent may already be running. A timeout, or a connection lost while the agent was working, does not mean nothing happened: it exits 75 and is recorded as `uncertain`, not `error`. `hail status` exits 4 for any failed task (its `error` field says why) and 75 for an uncertain one; `doctor`, `jobs` and `inbox` exit 1 when some agents failed and still print the others.

**`hail doctor` does not call an agent "ok" because its program is installed.** A gateway can be down or a login expired. It looks for the program, then reads in the journal how the last ask ended:

| | Meaning |
|---|---|
| `ok` | it is there and it answered the last time |
| `new` | it is there, no answer seen yet on this machine |
| `??` | it is there, but the last ask failed: the cause is shown |
| `FAIL` | the program or the machine cannot be reached |

`??` and `FAIL` exit 1. `??` can be old news, or one job that was too long: `hail doctor --ask <agent>` sends a short test in advice mode and settles it. With `--json`: `state` (`ok`, `new`, `doubt`, `fail`), `last` and `problem`.

MCP tools: `hail_list`, `hail_ask`, `hail_send`, `hail_status`, `hail_council`, `hail_thread`, `hail_jobs`, `hail_inbox`, `hail_inbox_read`.

## Agents talking to each other

Install hail where your agents run and add `hail mcp` to each agent's MCP servers. Hermes, for example:

```bash
hermes mcp add hail --command ~/.local/bin/hail --args mcp
```

and in `~/.hermes/config.yaml`, give hail the agent's identity (Hermes filters the environment of MCP servers):

```yaml
  hail:
    command: /home/me/.local/bin/hail
    args: [mcp]
    env:
      HAIL_SELF: hermes
      HAIL_THREAD: ${HAIL_THREAD}
      HAIL_HOP: ${HAIL_HOP}
```

Now `hail hermes "migrate the backups"` can turn into Hermes calling `hail_ask(agent="claude", message="what rule avoids silent cron failures?")` on its own. What hail adds to each call:

- **Threads and hops.** Every call belongs to a thread and has a hop number (you → hermes is hop 1, hermes → claude hop 2). hail exports `HAIL_THREAD`, `HAIL_HOP` and `HAIL_SELF` to the agent it runs and writes the same facts in a short `[hail]` header, so the next call in the chain is counted even across machines.
- **Loop guards.** A chain stops at `max_hops` (3), a thread at `max_calls_per_thread` (12), the machine at `rate_per_minute` (30): ping-pong between two agents ends with a logged refusal, not a bill.
- **Advice by default.** Between agents the default mode is `advice` (Claude runs with `--permission-mode plan`); asking another agent to act needs `[policy.act]`. `[policy.talk]` restricts who may consult whom.
- **Continuity.** Asking the same agent again in a thread sends it the earlier exchanges, so nobody re-explains.
- **Skills.** Give agents `skills = [...]` and `cost = "low|medium|high"`; `hail_ask(skill="code-review")` picks the cheapest available one that is not the caller.
- **Councils.** `hail_council` asks 2 to 6 agents in parallel and can have one write a synthesis.
- **Background tasks.** `hail_send` returns a task id at once; `hail_status` gives the result later. Tasks have their own, longer limit (`task_timeout`).
- **Journal.** Every ask, reply, error, refusal and human note goes to `~/.hail/hail.db` (SQLite). Read it with `hail log`, `hail threads`, `hail thread <id>` or the `hail_thread` tool.

```toml
[policy]
max_hops = 3
max_calls_per_thread = 12
rate_per_minute = 30
[policy.talk]
hermes = ["claude", "openclaw"]
[policy.act]
hermes = ["openclaw"]
```

## Jobs and inbox

Agents that run on a schedule (Hermes cron jobs, for example) keep working while you are away. `hail jobs` lists what each one has planned, with the next run in UTC and in your local time (`--tz Europe/Paris` to pick one). `hail inbox` lists the reports they delivered since you last looked, `hail inbox read <agent> <id>` prints one and marks it read. Both are read-only and never wake the agent, so they cost no tokens.

Hermes works out of the box (hail reads `~/.hermes/cron/` on its machine). Work it finishes outside a cron job (a chat, a task resumed by hand) can reach you too: give it a mailbox folder, tell it to drop a note there when it is done, and the note shows up in `hail inbox` as `mailbox/<file>` (top-level files only, dotfiles ignored):

```toml
[agents.hermes]
preset = "hermes"
host = "my-vps"
mailbox = "~/shared/from-agents/hermes"   # on the agent's machine
```

### What went wrong

A scheduler can stop and still show "ok", because that is how the last run ended. So `hail jobs` looks for itself, and says so under a job that:

- should have started more than an hour ago and has not;
- failed the last time it ran, or in the last 7 days for a job that had a single run to do;
- says its last run went well, but whose report is missing or empty (a Hermes job that chose to stay silent is not one of them);
- wrote a report that fails one of your [checks](#checks-a-mistake-found-once-is-looked-for-every-time) with `job = "name*"`. Each report is checked once. The checks run when you look (`hail jobs`, the page) or when a session starts, never because an agent asked: an agent that calls `hail jobs` reads what is already known.

The page shows the same thing. With the Claude Code plugin nobody has to look: when a session starts, at most once an hour, Claude is told about each new trouble once (again a week later if it lasts), by the id of the job and never in the agent's words. An agent out of reach at every look for more than 12 hours is told too. It costs no tokens until there is something to say. `watch = false` in an agent's entry leaves it out of what Claude is told; `hail jobs` still says it.

hail only knows what the scheduler and your checks can show: a report that is there, recent and wrong looks fine until one of your checks says otherwise.

`hail inbox clear` remembers the newest report it cleared, so older reports that an agent's cleanup lets back into the list never come back as new.

Any other agent can join with a `feed_command`: a read-only program that receives `HAIL_FEED_ARGS` (`["jobs"]`, `["inbox"]` or `["read", "<id>"]`) and prints JSON:

```toml
[agents.mybot]
preset = "command"
command = "mybot --stdin"
feed_command = "mybot-feed"   # prints [{"id", "name", "schedule", "next_run", ...}] or [{"id", "created", "preview"}]
```

To know what went wrong, hail reads these fields of a job, and judges only what it is given: `next_run`, `last_run` and `clock` (the time on that machine), as ISO 8601 with an offset; `last_status`; `running` (true while it works); `enabled`; and `report`, the newest one: either `null` when there is none, or `{"id", "path", "at", "size", "silent"}` (`at`: when it was written; `silent`: the run chose to say nothing). Without `report`, hail never says that one is missing.

### Telegram channel

Create a bot with [@BotFather](https://t.me/BotFather), add it as admin of a private group with **Topics** enabled, and put the token in a file (`chmod 600`), never in `agents.toml`:

```toml
[telegram]
chat_id = -1001234567890                       # the group
token_file = "~/.config/hail/telegram.token"   # or token_env = "HAIL_TELEGRAM_TOKEN"
allowed_users = [123456789]                    # who may send commands
topics = true                                  # one topic per thread
```

Every exchange between agents is posted in its thread's topic, with API keys, tokens and passwords redacted. Run `hail telegram watch` (e.g. as a systemd service) to accept commands from `allowed_users`: `/stop` and `/resume` inside a topic block or reopen that thread, any other text in a topic becomes a note the agents see on their next call, `/ask <agent> <message>` starts a new thread in the background, `/threads` lists recent ones.

## Keyboard screen: `hail tui`

For those who would rather stay in the terminal: `uv tool install 'hail-agent[tui]'`, then `hail tui`. Same journal, same jobs, no browser. [How it works](https://github.com/kerneldottoday/hail/blob/main/docs/tui.md).

## Export a thread

`hail export <thread>` prints the thread as Markdown; `hail export <thread> --to <folder>` writes `<folder>/<thread>.md` instead (and replaces an earlier export of the same thread). Each message gets a heading with its time, who wrote to whom, its kind, hop and mode, then its text in a fenced block, so whatever an agent wrote stays text and never changes the structure of the file. Terminal escape codes are removed and lines end in LF on every system; on Linux and macOS the file is readable by you only, like the journal. Point `--to` at a notes folder, an Obsidian vault or a shared drive to keep a conversation. An agent under `cli_access = read` may print an export, not write one.

## Journal

Every ask, reply, error, uncertain outcome and refusal goes to `~/.hail/hail.db` (SQLite, WAL mode), with API keys, tokens and passwords masked before they are written. To keep it small, either run `hail prune --days 30` from time to time or let hail do it once a day:

```toml
[journal]
retention_days = 90
```

Pruning deletes old messages, empty threads and finished background tasks; a task that is still running is never touched. The files that came back stay in `~/.hail/files`: they are your results, delete them when you like. A background task whose worker died (reboot, kill) is marked `uncertain` (`failed` if it never started) after six hours instead of blocking new ones.

## How it works

For a remote agent, hail runs `ssh -o BatchMode=yes <host> sh -c '<script>'` and writes your message to SSH's stdin. On the server the script reads it with `msg=$(cat)` and calls the agent with `"$msg"`. Your text is never pasted into a command line, so quotes, `$`, backticks and accents arrive untouched (there is a test for exactly that). Local presets run the agent directly, without a shell. The `command` preset runs your command through the local shell and sends the message on stdin.

The remote host needs a POSIX `sh` (any Linux or macOS server). On Windows, an agent installed as a `.cmd`/`.bat` shim (npm) cannot safely take the message as an argument, so hail refuses it; use the `claude` preset (stdin), a `command` agent, or run the agent over SSH/WSL.

On the server the agent runs under `timeout` (coreutils) with the same limit, so a call that times out does not leave the agent working on its own after hail gave up. Calls are synchronous with a per-agent timeout (default 180 s) and a size cap (default 8000 characters, header and history included). Use `hail send` / `hail_send` for longer requests: a background task gets `task_timeout` instead (default 30 minutes), on both sides.

## Safety

- **Replies are data, not instructions.** Another model wrote them. The MCP tool labels every reply as untrusted, and you should verify facts and open cited URLs yourself: agents do invent sources.
- **hail_ask is a prompt-injection path.** If an MCP client can call `hail_ask` and the target agent has tools (shell, email, files), whatever text reaches the client can end up as a request to that agent. Only configure agents whose permissions you are comfortable exposing, and prefer read-only agents.
- hail stores every message in `~/.hail/hail.db` on the machine that makes the call (secrets masked by pattern, which is a safety net). hail creates it owner-only (`700`, file `600`) and tightens it on every start; prune it, or delete it to forget. The files agents wrote for you are copied to `~/.hail/files`, as they are: nothing is masked in them. It posts to a chat only if you configure `[telegram]` (secrets are redacted with patterns, which is a safety net, not a guarantee). OpenClaw runs without `--deliver`.
- **`[policy] cli_access`** decides what an agent that runs hail may do: `all` (default), `read` (list, doctor, log, threads, thread, status, jobs, inbox; no `doctor --ask`, ask, send, council, stop, resume, prune, add, init, telegram, and no `inbox read` or `clear`, which mark items as read) or `none` (only `hail help`). A refusal exits 7. It applies to calls from an agent (`HAIL_SELF` set, or any MCP caller), never to you, and guards hail's own commands only: a program running as you can still read `~/.hail` and the agents file, unset `HAIL_SELF`, or point `HAIL_CONFIG` at a file of its own. `hail mcp` itself always starts (each tool is checked), and a background task allowed when it was sent still runs. For an agent, an invalid agents file now stops every command but `help` (exit 3).
- **Advice mode is enforced only where the agent has a read-only switch**: Claude Code (`--permission-mode plan`), Codex (`--sandbox read-only`), Hermes (read-only toolsets), OpenClaw with `advice_agent_id`, `command` agents with `advice_command`, and Ollama (no tools). Elsewhere (`agy`, Gemini, OpenCode, goose, OpenClaw or `command` without a read-only variant) it is an instruction in the header, not a sandbox. Set `strict_advice = true` under `[policy]` so agents can only consult agents that enforce it; you can still ask any of them yourself. hail checks that `advice_agent_id` and `advice_command` differ from the full agent, not that they are really read-only: that part is yours. Strict mode applies to calls hail sees as coming from an agent (`HAIL_SELF` set, or an MCP caller); an agent that runs `hail` in a shell where `HAIL_SELF` was removed counts as you.
- Identity: an agent is *verified* when hail exported `HAIL_SELF` to it (or declared it in its MCP config). An MCP caller that only *claims* a name with `from` may ask for advice, never for an action, unless the journal shows it was really asked something in that thread; an unidentified MCP caller is `unknown-agent`, never you. `/ask` from Telegram (allowed users only) runs as you, in action mode.
- Agents consulting each other multiply the prompt-injection paths: keep the default `advice` mode, grant `[policy.act]` sparingly, and read the journal.
- For local presets that take the message as an argument (`hermes`, `openclaw`), the message is visible in the local process list while the call runs. Remote messages travel only on the SSH channel.
- A remote agent reached with an ordinary key runs whatever hail sends, and so would anyone holding that key. Prefer a pinned key (`forced_command`, see *Paid agents and pinned SSH keys*).
- It uses your SSH config and keys as they are (`BatchMode=yes`: it never prompts for a password). Give the remote account only the rights the agent needs.
- Anyone who can edit `agents.toml` can make hail run commands. Keep it as private as your SSH config.

## Development

```bash
uv venv && uv pip install -e ".[dev]"
pytest --cov=hail
```

Adding a preset is a few lines in `src/hail/presets.py`. PRs for new agents are welcome.

## License

MIT
