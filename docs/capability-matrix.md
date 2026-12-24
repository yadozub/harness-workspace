# Harness capability matrix

- Card: HW0.1 (`../TASKS.md`)
- Date: 2026-12-24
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
| Export a transcript | `unknown` | Command-line tool `documented`: ZIP and Markdown; `unavailable` on `PATH`; desktop ZIP implementation observed, actual export and desktop Markdown command `unknown` | B-D2, B-D3, B-D12, B-E1, B-E7, B-E10 |
| Session and workspace IDs exposed to Bash | `unknown` | `verified`: both variables are set and nonempty | B-E8; B-D10 |
| Lifecycle hooks | `verified`: a `SessionStart` and a `Stop` hook run from the user configuration and inject context; a hook declared in a workspace is blocked until it is trusted | `documented`: 20 events; none configured | A-D2, A-E9, A-E10; B-D5, B-E6 |
| Project-level hooks | Supported behind a trust gate: `<repo>/.zcode/config.json` needs `hooks.enabled: true` and a review in the settings of the application; the bundled guide describes no gate for the configuration of a workspace, the application raises one | `unsupported`: user configuration or local plugins only | A-D2, A-E9; B-D5 |
| Hook receives session ID and project directory | `verified`: the session identifier arrives as a template variable and the directory as an environment variable | `documented`: standard input JSON | A-D2, A-E10; B-D5 |
| MCP server exposing a status-reader tool | `documented`; a plugin MCP tool call is `verified` | `documented`; not exercised | A-D3, A-E7; B-D6 |
| Project MCP configuration | Auto-connected without a trust gate | Enabled only in a trusted workspace | A-D3; B-D6, B-D11 |
| Skills and slash commands | `documented`; plugin skills loaded | `documented`; `Skill` tool present | A-D1, A-D4; B-D7, B-E3 |
| Shared skill directory `.agents/skills/` | `documented`: user and workspace scope | `documented`: user and project scope | A-D1; B-D7 |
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

Not exercised in harness B: export, hooks, MCP servers, skills, `:steer` and `:cancel`.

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

**Hooks.** harness A supports exactly `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PostToolUseFailure` and `Stop`; `Notification`, `SubagentStop` and `PreCompact` are not supported (A-D2). A hook declared in the configuration of a workspace is held back by the application until a person trusts it in its settings; for a session started in the background no review request was seen in the log (A-E9). A hook in the user configuration runs without a review, in every workspace, so it has to check the directory of the session itself (A-E10). harness B documents 20 events including `SessionStart`, `SessionEnd`, `PreCompact` and `SubagentStop`, with rules only in user-level `config.toml` and local plugins (B-D5). Both harnesses let a hook inject context and block a tool call, and both are fail-open unless the hook blocks deliberately.

**MCP and skills.** harness A reads MCP servers from `<repo>/.zcode/config.json`, `~/.zcode/cli/config.json` or the fallback `.agents/mcp.json` (A-D3). harness B reads `~/.kimi-code/mcp.json` and the project `.kimi-code/mcp.json` behind a workspace trust gate (B-D6). Both document discovery of skills in `.agents/skills/` (A-D1, B-D7). Whether one `SKILL.md` satisfies both formats was not tested.

**Session access.** harness B stores sessions under `~/.kimi-code/sessions/<workspaceId>/<sessionId>/` and asks that they are not edited by hand (B-D4). Its local server requires version 2.7.0 of the command-line tool or 1.4.0 of the desktop application and serves its own guide and schemas (B-D8, B-D9, B-D10). A Bash call inside a session of harness B received nonempty `KIMI_CODE_WORKSPACE_ID` and `KIMI_CODE_SESSION_ID` values (B-D10, B-E8).

**Credentials.** harness B keeps provider keys in `config.toml` or `credentials/` and the local server token in `server.token` (B-D11). harness A keeps credentials in its configuration directory. Harness home directories must never be copied into a workspace.

## Handoff paths

**Manual, filesystem only — viable in both directions.**

1. Start a session by opening the shared workspace folder in either harness. The protocol in `AGENTS.md` is applied automatically (A-E3, B-E4, B-E9).
2. Publish a concise status by writing a journal, one registry line and `STATUS.md` (A-E2).
3. Read the other harness's status from the same files. This revision was started that way: a session of harness A found the project, the stop point and the next step left by a session of harness B without a pasted transcript.
4. Resolve a project's local status document through the project registry and card, or call the status reader of the project.

**Automated, from harness A to harness B — verified with one manual step.** A process outside harness B can list workspaces and sessions, create a session in the right workspace, read context (B-E1 to B-E5), submit a brief, await the turn and read the reply (B-E11). The manual step was one approval of a tool call, given in the desktop window. It happened once: the handed-off session followed step 3 of the manual path on its own and continued the work.

**Manual and automated paths compared.** Both directions of a handoff ran on 2026-12-24: a session of harness A continued from the files left by a session of harness B, and a new session of harness B continued from the files left by the session of harness A. At that time the status reader of HW0.2 did not exist, and each session resolved the registry by reading the files itself. HW0.3 was accepted later with the reader (B-E12).

**With the status reader, from harness A to harness B — verified (B-E12).** The brief no longer describes the state of the work. It names the workspace and the commands of the reader; the handed-off session resolves the project, the current card, the stop point and the next action from the output of the reader and records what it ran. The price is one approval per tool call of the handed-off session, given by the calling session.

**Automated, from harness B to harness A — no path found.** No external entry into harness A was found (A-E8). The fallback is manual: a session of harness A is opened in the workspace by hand. Inside harness A, `CreateSession` and `SendToSession` are exposed.

## Findings that affect the design

1. The baseline of decision D1 holds in both harnesses: files plus an auto-loaded `AGENTS.md` are enough for a handoff, with no API.
2. The two harnesses are asymmetric. harness B can be driven from outside; harness A, as far as observed, cannot. An adapter must treat "start a session in the other harness" as optional.
3. Both harnesses can supply their native session identifier to a hook or a script, so a session record can link back to the raw transcript kept in its source harness (D3; A-D2, B-E8). In both this is verified: from inside a session in harness B (B-E8) and in a real hook run in harness A (A-E10).
4. `.agents/skills/` is the only extension location both harnesses document. It is the first candidate for packaging a status reader for both.
5. A hook of harness A declared in the configuration of a workspace is not active when it is configured: in the observation it stayed blocked until trusted, and for a session created from another session no review request appeared in the log (A-E9). The user configuration runs without a review, in every workspace, so a hook there has to check the directory of the session itself (A-E10). Plan the reminder as a help that may be absent, and confirm it from the log of the script before relying on it.

## Open items

- The hooks of harness A run from the user configuration; a declaration in a workspace was never trusted. Whether the review in the settings works, and whether a change of the script makes a trust stale, stays `unknown` (A-E9).
- A handed-off session asks for an approval on every tool call: twenty-two in B-E12, all given by the calling session. Whether a session can be created with approvals waived was not investigated.
- Run an actual transcript export from the desktop application of harness B. ZIP and Markdown are documented for the command-line tool; `kimi` is unavailable on `PATH`, and only the desktop ZIP implementation was observed locally (B-E7, B-E10).
- Confirm the hooks of harness B from inside a session; the injected Bash session variables are already verified (B-E8).
- Transcript export in harness A.
- Whether one `SKILL.md` works in both harnesses.
- Whether the desktop application of harness B honours `[[hooks]]` documented for its command-line tool.
