# Harness capability matrix

- Card: HW0.1. The cards and the decisions of the project are working documents kept in the checkout; neither is part of the repository.
- Date: 2026-12-24; updated 2026-12-26
- Names of products, vendors, models and people are deliberately absent. The two harnesses are called harness A and harness B. Technical identifiers such as paths, commands, variables and addresses are kept, so that every claim can be reproduced.
- Session identifiers, ports and tokens are deliberately omitted.

## Harnesses observed

Capabilities belong to the harness, not to the model: the same model in another harness has a different capability set.

| Harness | Observed version | How it was observed |
|---|---|---|
| harness A | Desktop application with a built-in agent command-line interface, 4.2.1 | From inside a session and its bundled configuration guide |
| harness B | Desktop application with a local server, 1.8.0 (server 2.11.0) | Public documentation, file names under its configuration directory, calls to its local server, checks from inside a session |

Both harnesses had the same shared workspace folder open on the observed machine.

## Status vocabulary

| Status | Meaning |
|---|---|
| `verified` | Reproduced by an experiment listed below |
| `documented` | Stated by the harness documentation; not exercised |
| `unsupported` | The documentation states the absence |
| `unavailable` | Documented, but not usable in the observed environment |
| `unknown` | Not investigated, or no evidence found |

`documented` and `unknown` are not promises. A feature must not be built on them.

## Matrix

| Capability | harness A | harness B | Evidence |
|---|---|---|---|
| Filesystem read and write, also outside the primary working directory | `verified` | `verified` | A-E1, A-E2, B-E3 |
| Project `AGENTS.md` at session start | `verified`: full text injected | `verified`: full text in the system context, confirmed from outside and from inside | A-E3, B-E4, B-E9; A-D1, B-D11 |
| Project `AGENTS.md` created or changed during a session | `unknown` | `verified`: reminder items, the file is not re-injected | B-E3; B-D11 |
| Local session storage | Internal layout observed; not a supported interface | Documented layout, observed on disk | A-E5, B-E6; B-D4 |
| List and read sessions | `verified` from inside a session; external API `unknown` | `verified` from any local process | A-E4, B-E1, B-E2, B-E3; B-D10 |
| Start a session interactively | `verified`: open a workspace folder | `documented` | B-D1 |
| Start a session from another harness | Exposed only inside harness A (`CreateSession`, exercised from a session of harness A); no external entry found | `verified`: `POST /api/v1/sessions` | A-E4, A-E8, A-E11, B-E5, B-E12; B-D10 |
| One-shot headless run | `unknown`: a bundled script exists, no public command found | `documented` (`kimi -p`); `unavailable` here, no `kimi` on `PATH` | A-E8, B-E7; B-D2 |
| Submit work to a session | Exposed (`SendToSession`), not exercised | `verified`: prompt accepted, turn awaited, reply read; a whole task was carried through twenty-two tool approvals given from outside | A-E4; B-E11, B-E12, B-D10 |
| Approvals of a session started from outside | `unknown` | `verified`: with `agent_config.permission_mode` set to `yolo` at creation, a shell command and a file read ran without an approval; `manual` is the default and `auto` is documented only; allow rules and an approval with `scope: "session"` are documented | B-D2, B-D10, B-D11; B-E14, B-E17 |
| Export a transcript | `unknown` | `verified` through the local server: `POST /api/v1/sessions/{id}/export` returns a ZIP with the protocol log of the session, its state and diagnostic logs; command-line tool `documented`: ZIP and Markdown, `unavailable` on `PATH`; Markdown `unknown` | B-D2, B-D3, B-D12, B-E1, B-E7, B-E10, B-E16 |
| Session and workspace IDs exposed to Bash | `unknown` | `verified`: both variables are set and nonempty | B-E8; B-D10 |
| Lifecycle hooks | `verified`: `SessionStart`, `UserPromptSubmit` and `Stop` hooks run from the user configuration, and the text printed at the first two is injected; a hook declared in a workspace is blocked until it is trusted | `verified`: `SessionStart`, `UserPromptSubmit` and `Stop` hooks run from the user configuration and reach running sessions without a restart; the text printed at the first two is injected and the text printed at `Stop` is dropped | A-D2, A-E9, A-E10, A-E13; B-D5, B-E15, B-E18 |
| Project-level hooks | Supported behind a trust gate: `<repo>/.zcode/config.json` needs `hooks.enabled: true` and a review in the settings of the application; the bundled guide describes no gate for the configuration of a workspace, the application raises one | `unsupported`: user configuration or local plugins only | A-D2, A-E9; B-D5 |
| Hook receives session ID and project directory | `verified`: the session identifier arrives as a template variable and the directory as an environment variable | `verified`: the event arrives as JSON on standard input, with `session_id` and `cwd`; the reminder reads it with `--session -` | A-D2, A-E10; B-D5, B-E15 |
| A reminder to close a session row | `verified`: delivered once at the next prompt after a turn changed the journal of an open row | `verified`: the same | A-E13, B-E18 |
| MCP server exposing a status-reader tool | `documented`; a plugin MCP tool call is `verified` | `documented`; not exercised | A-D3, A-E7; B-D6 |
| Project MCP configuration | Auto-connected without a trust gate | Enabled only in a trusted workspace | A-D3; B-D6, B-D11 |
| Skills and slash commands | `verified`: a skill of the workspace is listed and invoked by name | `verified`: `/skill:<name>` invokes a skill of the workspace | A-D1, A-D4, A-E12; B-D7, B-E13 |
| Shared skill directory `.agents/skills/` | `verified`: a skill of the workspace is discovered without a restart | `verified`: found in a workspace that is not a repository | A-D1, A-E12; B-D7, B-E13 |
| Subagents | Exposed, not exercised | Tools present, not exercised | A-E4; B-E3 |
| Scheduled automation | Exposed, not exercised | Tools present, not exercised | A-E4; B-E3, B-D4 |
| Persistent memory per project | Present: directory per project | `unknown` | A-E5, A-E6 |
| Plugin packaging | `documented`: skills, commands, hooks, MCP servers, agents | `documented` (page not read) | A-D1; B-D4 |

## Experiments

All experiments ran on 2026-12-24 on the observed machine. No private session content and no credential value was opened or recorded.

### harness A

- **A-E1 Filesystem read.** Reading and listing files in the shared workspace and in a registered project directory outside the primary working directory succeeded.
- **A-E2 Filesystem write.** Writing a new journal, the session registry, `STATUS.md` in the shared workspace and this file in the project directory succeeded.
- **A-E3 Instruction file.** The session began with the full text of the workspace `AGENTS.md` already in its context, injected by the harness as project instructions. No tool call read it.
- **A-E4 Session tools.** `ListProjects` returned the harness project list (identifier and title). `ListSessions` with a query returned the current session with its `workspacePath`. `ReadSession` with `view: "summary"` returned `status: "running"` and an `executionId`. A query matching only the truncated part of a title returned nothing. Further session, automation and subagent tools are exposed in the same toolset and were not exercised.
- **A-E5 Storage layout (metadata only).** A SQLite database, a per-session model input and output log `model-io-<session>.jsonl`, per-session agent and execution directories, a task index and a per-project memory directory. The format is internal and undocumented.
- **A-E6 Configuration state.** No user-scope CLI config file, no workspace `.zcode/` directory and no `hooks` or `mcp` keys in the application configuration. No configuration-file hooks and no file-configured MCP servers exist; MCP tools in the session come from plugins. This was the state before the hooks of A-E9 and A-E10 were configured.
- **A-E7 MCP tool call.** A tool provided by a plugin's MCP server was called successfully.
- **A-E8 External entry points.** No `zcode` command on `PATH`. The agent command-line interface exists as a bundled script inside the application; no public command or endpoint is documented.
- **A-E9 Workspace hook, blocked before a review.** Two hooks, `SessionStart` and `Stop`, were configured in `<workspace>/.zcode/config.json` as process hooks that call one script, with `hooks.enabled: true`. A new session was created in that workspace and asked whether the summary the hook injects was in its context. It answered that no such text was present. The application log of that day held four records `config.project_hooks.pending_trust` with the message "Project hooks are pending workspace trust and remain blocked" and one event `workspace_hook_admission_updated`. The hook log that the script writes on every run was never created, so the script did not run. Called by hand and in tests, the same script printed a valid document and exited with 0. The interface strings of the application name a "Hooks" section of the settings, a notice that hooks can run outside of the sandbox and a "Trust" action. The trust was not granted during the observation. The bundled guide (A-D2) states that hooks from a user or workspace configuration have no trust gate; the observed application has one for the configuration of a workspace, and the observation wins. Whether a hook fires in harness A once it is trusted stays `unknown`.
- **A-E10 Workspace hook from the user configuration.** The same two hooks, `SessionStart` and `Stop`, were declared in the user configuration of harness A, `~/.zcode/cli/config.json`, with `hooks.enabled: true`, after an explicit authorization to run them. No review was asked. Two new sessions were created in the workspace; each found the injected summary in its context and quoted its lines. The log of the script held one `start` and one `stop` line per session; the stop lines report no reminder, because no open row was touched. The log records name `ZCODE_PROJECT_DIR` as the source of the session directory, so the script can stay silent outside the workspace; called by hand with another directory, it wrote nothing. After the declaration in the configuration of the workspace was removed, the warnings of A-E9 stopped.
- **A-E11 New session from inside a session.** `CreateSession` opened a new session in a chosen project with a first prompt; `WaitSessions` reported its end and `ReadSession` returned its reply. It was used for the checks of A-E9 and A-E10 and needs no window. For the handoff of B-E12 the session was created in harness B instead, where more than one session can be driven from outside.

### harness B

- **B-E1 Local server.** The instance file with `product: "kimi-code-desktop"` had a live process. `GET /api/v1/kap.md` and `GET /openapi.json` returned 200; the server reported version 2.11.0. The bearer token was read from `~/.kimi-code/server.token` into memory only.
- **B-E2 Workspaces and sessions.** `GET /api/v1/workspaces` returned the managed workspace whose root is the shared workspace folder. `GET /api/v1/sessions?workspace_id=…` returned its sessions with `client_kind`, `activity` and `last_turn_outcome`.
- **B-E3 Session context (metadata only).** `GET …/context/items` returned a paged list of items with `role`, `name`, `segment` and `tokens`, plus the list of 26 tools. An existing session held reminder items named `agents_md` (2) and `agents_md_change` (4) and tool-call records for `Read`, `Edit`, `Write` and `Bash`. The two reminder kinds are short notices, not the file text.
- **B-E4 Instruction file at start.** Temporary sessions were created in the shared workspace with `POST /api/v1/sessions` and no prompt, so no model was called. Their only context item was the system item (7815 tokens), and its text contained all six headings of the workspace `AGENTS.md`.
- **B-E5 Create and delete.** The same calls answered 200 with `client_kind: "desktop"`. Each temporary session was deleted with `:delete`; a following `GET` returned code 40401.
- **B-E6 Files under `~/.kimi-code` (names and key names only).** `session_index.jsonl` with 12 records (`clientKind`, `sessionDir`, `sessionId`, `visibility`, `workDir`); `config.toml` without a `[[hooks]]` table; no `mcp.json`; application version 1.8.0.
- **B-E7 CLI binary.** No `kimi` executable on `PATH`, confirmed both by an external check and by Bash inside a session.
- **B-E8 Session environment from inside.** A Bash call inside a session found `KIMI_CODE_SESSION_ID` and `KIMI_CODE_WORKSPACE_ID` set and nonempty. Their values were not printed or recorded.
- **B-E9 Instruction file from inside.** A session had the full shared-workspace `AGENTS.md` in its initial system context before any file-reading tool call. This confirms B-E4 for that session.
- **B-E10 Export surface, without running an export.** The current official documentation of the command-line tool was read in full: `kimi export` creates a debug ZIP; `/export-md` (alias `/export`) creates Markdown; `/export-debug-zip` creates a ZIP. In the observed environment `kimi` is absent from `PATH`. Inspection of the desktop application 1.8.0 found its `exportSession` RPC and the ZIP session-export API implementation, but found no `/export-md` or `/export-debug-zip` command strings. No export was executed and no transcript file was created; Markdown export in this desktop version remains `unknown`, not `unsupported`.
- **B-E11 Handoff through the local server.** From a session in harness A, a new session was created in the shared workspace and a short handoff brief was submitted with `POST …/prompts` (HTTP 200, `status: "running"`). The new session read the journal, the registry and the project rules named in the brief, with no pasted transcript, and requested approval for one shell command. The approval was resolved in the desktop window, not by the calling process. `:wait` reported the pending approval first and the completed turn later; the final reply was read with `GET …/agents/main/turns`. The session then registered itself and left its own journal.
- **B-E12 Handoff with the status reader.** A new session was created in the shared workspace through the local server, with a brief of 1100 characters. The brief named the workspace and the two commands of the reader and carried no transcript. The session called the reader for the workspace and for the project and named from its output the project, the current card, the stop point and the next action. It ran the test suite of the project (40 tests, `OK`), wrote its own journal and its own row in the session registry, and changed no file of the project. Every tool call of that session waited for an approval; twenty-two were given by the calling session. Afterwards a session of harness A found the new row with the reader, re-ran the tests and closed the card. This is also the first run of the reader and of the tests in harness B.
- **A-E12 Skill from the shared directory.** A skill named `status-reader` was installed as `.agents/skills/status-reader/SKILL.md` in the shared workspace, which is not a repository. Without a restart it appeared in the list of skills of a running session. A new session created in that workspace answered that the skill exists and invoked it through the skill tool, as the application log records; its next tool call waited for an approval, which cannot be given from outside, so the session was stopped. The skill was then invoked by name, with the project ID as the argument, in another session of harness A. The reader ran as the skill instructs and printed the state of the project.
- **A-E13 Reminder at the next prompt.** A third hook, `UserPromptSubmit`, was added to the user configuration of harness A next to the two of A-E10; it calls the reminder with the event `prompt`. A new session in the workspace wrote a story without tools while the journal of an open row was changed in the middle of its turn. The log of the script holds a `prompt` line before the turn and a `stop` line after it with one row waiting. At the next prompt the session quoted the reminder word for word and named the row. In an earlier turn of the same session, in which nothing changed, the same question was answered "no reminder". The hook ran for the first prompt of the session as well. After a review from a second harness changed the script, the check was repeated with the same result, and the session added on its own that it left the row alone because it was not its own.

Not exercised in harness B: MCP servers, `:steer` and `:cancel`.

- **B-E13 Skill from the shared directory.** The same file was found by a new session of harness B in the shared workspace, which is not a repository. Asked for `/skill:status-reader harness-workspace`, the session answered that the skill exists, ran `python -I <repository>/tools/status.py --workspace <workspace> --project harness-workspace`, which is the command written in the skill with the argument as the project ID, and quoted the current card and the latest handoff as the reader printed them. It changed no file. The command waited for one approval, given by the calling session.
- **B-E14 Permission modes, read only.** The schema the local server serves lists `agent_config.permission_mode` in the body of `POST /api/v1/sessions`, with the values `manual`, `yolo` and `auto`; the examples of its guide create sessions with `manual`. The same guide shows an approval answered with `scope: "session"` and, on every pending approval, an optional review `{ outcome, risk, reason }`. The public documentation names the three modes: `manual` is the default; `yolo` is called "Ask When Needed", where routine edits and commands run and risky actions, questions and plans still ask; `auto` is called "Never Ask", where everything runs and is decided automatically, and the built-in guards for dangerous commands, sensitive files and the control paths of a version control system are not active. It also describes `[[permission.rules]]` with `allow` for one tool or one command pattern, in the user configuration or in a trusted project; an explicit allow rule skips the built-in guards for what it matches (B-D2, B-D11). No rule was added. The desktop application honours a mode given at creation for `yolo` (B-E17), and whether to use it was decided outside a session the same day. `auto` and the rules were not tried.
- **B-E15 Hook from the user configuration.** The user configuration of harness B was copied aside and parsed; it held no hook rule. Two rules, `SessionStart` and `Stop`, were appended as `[[hooks]]` with `event`, `command` and `timeout` only; the command called the reminder with `--session -`. The file still parsed, and `GET /api/v1/config` of the running local server listed both rules at once, without a restart. A new session in the shared workspace, asked a question that needs no tool, answered that the text headed "Workspace state at session start" was in its context and quoted its first lines and its first active task exactly. The log of the script held a `start` line for that session with `stdin:cwd` as the source of its directory. A journal of an open row was changed while the session ran: at the end of the turn the log held a `stop` line with a reminder, and the script printed it. Asked at the next turn, the session answered "no reminder", and the protocol log of the session, exported afterwards, holds the start text as an appended message and no trace of the stop text. A second session, created in a temporary folder outside the workspace, left the log unchanged. The sessions, the temporary workspace and the folder were removed afterwards, and the configuration was restored byte for byte with the copy aside deleted. By a decision the same day the two rules were added again and stay; since 2026-12-26 there are three (B-E18).
- **B-E16 Export through the local server.** `POST /api/v1/sessions/{id}/export` with an empty JSON object answered 200 with `application/zip`: 76,418 bytes for a session of two short turns. Six entries: `manifest.json` with versions, times, the title and three local paths; `agents/main/wire.jsonl`, the protocol log, 29 lines and 231,515 bytes, with records such as `turn.prompt`, `context.append_message`, `turn.ended` and `usage.record`; `state.json`; `notify/state.json`; a session log; and the global diagnostic log, which was not opened because it can hold events of other sessions. The export is not Markdown, and a reader needs the wire format. The archive was read in memory and not kept. A request with an empty body is refused; a JSON object, even an empty one, is required.
- **B-E17 Session in `yolo`.** A session was created in the shared workspace with `agent_config.permission_mode` set to `yolo` and a brief that allowed reading only: one shell command, the status reader, and one file read. Both tool calls ran and the turn completed in 17 seconds. The calling process, which polls for pending approvals, saw none, and the session records no interaction; the same reader command had waited for one approval in `manual` (B-E13). The session also confirmed the summary it received at its start. No risky action was attempted, so that the mode still asks for one is documented, not exercised. The session was archived afterwards.
- **B-E18 Reminder at the next prompt.** The rule block in the user configuration of harness B was replaced by three rules, `SessionStart`, `UserPromptSubmit` and `Stop`, and the server listed all three at once. A new session in the workspace wrote a story without tools while the journal of an open row was changed in the middle of its turn. The log holds `start`, `prompt`, `stop` with one row waiting and `prompt` with one row delivered. At that prompt the session quoted the reminder word for word and named the row. After a quiet turn the same question was answered "no reminder". After the review changes the check was repeated with the same result; the log then holds `saved` for the stop and `delivered` for the prompt.

## Documentation sources

- **A-D1** `zcode-guide` 0.3.0, `skills/zcode-configuration-guide/SKILL.md`: instruction files, skills, commands, MCP, hooks and plugins — locations, precedence, auto-connect.
- **A-D2** `zcode-guide` 0.3.0, `skills/diagnosing-hooks/SKILL.md`: the seven events, unsupported events, schema, template variables, output and exit codes.
- **A-D3** `zcode-guide` 0.3.0, `skills/diagnosing-mcp/SKILL.md`: MCP locations, strict schema, no template expansion in configuration files, transports.
- **A-D4** `zcode-guide` 0.3.0, `skills/diagnosing-commands/SKILL.md`: command format and argument substitution.
- **B-D1** `https://www.kimi.com/code/docs/en/kimi-code-cli/guides/getting-started.html`
- **B-D2** `…/kimi-code-cli/reference/kimi-command.html`
- **B-D3** `…/kimi-code-cli/guides/sessions.html`
- **B-D4** `…/kimi-code-cli/configuration/data-locations.html`
- **B-D5** `…/kimi-code-cli/customization/hooks.html`
- **B-D6** `…/kimi-code-cli/customization/mcp.html`
- **B-D7** `…/kimi-code-cli/customization/skills.html`
- **B-D8** `…/kimi-code-cli/guides/other-agents.html`
- **B-D9** `https://cdn.kimi.ai/kimi-code/skills/use-kimi-code.md`
- **B-D10** `GET /api/v1/kap.md` and `GET /openapi.json` of the running local server.
- **B-D11** `…/kimi-code-cli/configuration/config-files.html`
- **B-D12** `…/kimi-code-cli/reference/slash-commands.html`

B-D2, B-D3 and B-D12 were re-read as full text during a targeted review from inside a session. B-D1 and B-D4 to B-D8 were read through a summarizing fetch tool; re-check those pages before relying on a detail in code. B-D9, B-D10 and B-D11 were read as full text.

### Details worth keeping

**Instruction files.** harness A searches for `AGENTS.md` from the working directory up to the project root and injects the user-level `AGENTS.md` first (A-D1). harness B keeps watchers that reload `AGENTS.md` (B-D11) and injects `additionalContext` through hooks (B-D5).

**Hooks.** harness A supports exactly `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PostToolUseFailure` and `Stop`; `Notification`, `SubagentStop` and `PreCompact` are not supported (A-D2). A hook declared in the configuration of a workspace is held back by the application until a person trusts it in its settings; for a session started in the background no review request was seen in the log (A-E9). A hook in the user configuration runs without a review, in every workspace, so it has to check the directory of the session itself (A-E10). harness B documents 20 events including `SessionStart`, `SessionEnd`, `PreCompact` and `SubagentStop`, with rules only in user-level `config.toml` and local plugins (B-D5). Both harnesses let a hook inject context and block a tool call, and both are fail-open unless the hook blocks deliberately. In harness B the event arrives as a document on standard input, and at `Stop` only a block reaches the session: text printed with exit code 0 is dropped (B-E15). A hook at `UserPromptSubmit` injects context in both harnesses (A-E13, B-E18).

**MCP and skills.** harness A reads MCP servers from `<repo>/.zcode/config.json`, `~/.zcode/cli/config.json` or the fallback `.agents/mcp.json` (A-D3). harness B reads `~/.kimi-code/mcp.json` and the project `.kimi-code/mcp.json` behind a workspace trust gate (B-D6). Both document discovery of skills in `.agents/skills/` (A-D1, B-D7). One `SKILL.md` with `name` and `description` in its frontmatter satisfied both harnesses (A-E12, B-E13).

**Session access.** harness B stores sessions under `~/.kimi-code/sessions/<workspaceId>/<sessionId>/` and asks that they are not edited by hand (B-D4). Its local server requires version 2.7.0 of the command-line tool or 1.4.0 of the desktop application and serves its own guide and schemas (B-D8, B-D9, B-D10). A Bash call inside a session of harness B received nonempty `KIMI_CODE_WORKSPACE_ID` and `KIMI_CODE_SESSION_ID` values (B-D10, B-E8). Its local server exports one session as a ZIP of the protocol log, the state and the diagnostic logs (B-E16).

**Credentials.** harness B keeps provider keys in `config.toml` or `credentials/` and the local server token in `server.token` (B-D11). harness A keeps credentials in its configuration directory. Harness home directories must never be copied into a workspace.

## Handoff paths

**Manual, filesystem only — viable in both directions.**

1. Start a session by opening the shared workspace folder in either harness. The protocol in `AGENTS.md` is applied automatically (A-E3, B-E4, B-E9).
2. Publish a concise status by writing a journal, one registry line and `STATUS.md` (A-E2).
3. Read the other harness's status from the same files. This revision was started that way: a session of harness A found the project, the stop point and the next step left by a session of harness B without a pasted transcript.
4. Resolve a project's local status document through the project registry and card, or call the status reader of the project, or ask for its skill `status-reader`.

**Automated, from harness A to harness B — verified with one manual step.** A process outside harness B can list workspaces and sessions, create a session in the right workspace, read context (B-E1 to B-E5), submit a brief, await the turn and read the reply (B-E11). The manual step was one approval of a tool call, given in the desktop window. It happened once: the handed-off session followed step 3 of the manual path on its own and continued the work.

**Manual and automated paths compared.** Both directions of a handoff ran on 2026-12-24: a session of harness A continued from the files left by a session of harness B, and a new session of harness B continued from the files left by the session of harness A. At that time the status reader of HW0.2 did not exist, and each session resolved the registry by reading the files itself. HW0.3 was accepted later with the reader (B-E12).

**With the status reader, from harness A to harness B — verified (B-E12).** The brief no longer describes the state of the work. It names the workspace and the commands of the reader; the handed-off session resolves the project, the current card, the stop point and the next action from the output of the reader and records what it ran. The price is one approval per tool call of the handed-off session, given by the calling session. A session created for a handoff now starts in `yolo`, by a decision from outside a session: routine calls run without an approval, as two read-only calls showed (B-E17).

**Automated, from harness B to harness A — no path found.** No external entry into harness A was found (A-E8). The fallback is manual: a session of harness A is opened in the workspace by hand. Inside harness A, `CreateSession` and `SendToSession` are exposed.

## Findings that affect the design

1. The file-based baseline holds in both harnesses: files plus an auto-loaded `AGENTS.md` are enough for a handoff, with no API.
2. The two harnesses are asymmetric. harness B can be driven from outside; harness A, as far as observed, cannot. An adapter must treat "start a session in the other harness" as optional.
3. Both harnesses can supply their native session identifier to a hook or a script, so a session record can link back to the raw transcript kept in its source harness (A-D2, B-E8). In both this is verified: from inside a session in harness B (B-E8) and in a real hook run in harness A (A-E10).
4. `.agents/skills/` is the only extension location both harnesses document. It carries the status reader for both: one file, invoked by name (A-E12, B-E13).
5. A hook of harness A declared in the configuration of a workspace is not active when it is configured: in the observation it stayed blocked until trusted, and for a session created from another session no review request appeared in the log (A-E9). The user configuration runs without a review, in every workspace, so a hook there has to check the directory of the session itself (A-E10). Plan the reminder as a help that may be absent, and confirm it from the log of the script before relying on it.
6. Approvals can be narrowed at three levels in harness B: the mode of a session at its creation, an allow rule in a configuration, and a single approval remembered for the session (B-E14). Each removes a review that a person or a calling session would otherwise give. An adapter must treat "fewer approvals" as a grant from outside a session, never as its own default. The grant exists for sessions created in this workspace for a handoff.
7. The hooks of harness B need no review: a rule in its user configuration applies to running sessions at once (B-E15). The cost is the one of harness A — the rule runs in every session of that harness and has to stay silent outside the workspace — and its `Stop` event cannot add context. The reminder to close a row is therefore delivered at `UserPromptSubmit`, in both harnesses (A-E13, B-E18).

## Open items

- The hooks of harness A run from the user configuration; a declaration in a workspace was never trusted. Whether the review in the settings works, and whether a change of the script makes a trust stale, stays `unknown` (A-E9).
- A handed-off session asks for an approval on every tool call: twenty-two in B-E12, all given by the calling session. A session can be created in a mode that asks less, and rules can narrow the prompts (B-E14); whether to use either is a decision outside a session, not yet made.
- Markdown export of a session of harness B stays `unknown`; the local server returns the protocol log as a ZIP (B-E16).
- Transcript export in harness A.
- The reminder names every open row whose journal changed during the turn, also a row of another session that worked at the same time, so a session can be reminded of a row that is not its own (A-E13, B-E18). The text tells it to leave such rows alone. That was seen once: a session of harness A that was reminded of a row of another session answered that it left it alone (A-E13). Several sessions working at the same time were not exercised.
- In `yolo` a risky action should still ask (B-D2); that was not exercised (B-E17).
