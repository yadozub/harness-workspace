# Architecture

## Product boundary

Harness Workspace is a coordination and knowledge layer above independent agent harnesses. The harness executes work. The workspace connects projects, concise session state, and distilled knowledge.

The first version optimizes for a single user on a local machine. The design may later support shared or hosted workspaces, but those modes require separate security and concurrency decisions.

## Information layers

| Layer | Authoritative content | Retention |
|---|---|---|
| Harness transcript | Full interaction and tool activity | Owned by the harness |
| Session registry | Goal, state, stop point, next step, source link | Concise operational history |
| Project | Local rules, tasks, code, current status | Owned by the project |
| Knowledge | Verified facts, principles, decisions, reusable practices | Long-lived and reviewed |

Raw transcripts are evidence sources for extraction, not the default loading unit for a new session.

## Components

### Workspace registry

Maps stable project IDs to absolute or user-configured paths, required agent instructions, and local status documents. A project group may define independent component IDs. A project inside the workspace is named by a path relative to it, so the workspace moves with its projects; a relative path is read with either separator, and a path that is absolute only on another system is named and not read.

### Session registry

Stores one compact record per session. Each record has an ID, project scope, state, short result or stop point, next step, timestamp, and a journal or source link. Parallel sessions own separate records.

### Knowledge index

References small typed knowledge cards. A card records its source, verification, applicability, and supersession where relevant.

### Adapters

An adapter exposes only capabilities it can prove, such as:

- read a local project status document;
- register a session start;
- publish a session handoff;
- list accessible sessions;
- export a transcript;
- install or invoke lifecycle hooks.

Missing capabilities are reported explicitly. A filesystem adapter provides the baseline for projects with readable files. Harness-specific adapters may add automation without changing the information model.

### Workspace kit

`tools/workspace.py` makes a workspace from the templates of the repository and registers projects in it: a project, a project group with `--group`, and a component of a group by its id `group/component`. The templates hold the protocol in its general form; a workspace made with `--like` takes the rules, the templates and the decisions of a workspace that exists. A folder is a workspace when it holds `STATUS.md`, `sessions/INDEX.md` and `projects/INDEX.md`; the reminder of a harness serves the nearest folder that does. A later `init` keeps every file that exists and writes again the lines that hold a place — two in each of its two skills and one in the launcher of the reminder, `.agents/hooks/hook.py` — as long as they still run like their template, so a workspace or a repository which moved is named by its new paths; a line changed by hand stays. The launcher runs `tools/hook.py` of the repository for a rule of a hook that names it, passes every argument on and ends at once when the hook is not there; it names no harness and no workspace.

### Session tool

`tools/session.py` opens and closes a session through the files of the protocol. `start` makes a journal from the template of the workspace, claims a row of the session registry and names the task in the status file; `close` completes that row, sets the state of the journal and moves the task to the last result. The judgement stays with the session: it writes the journal and decides when the work is done. The tool reads the column names of the registry, so a workspace in either language the reader knows is served.

### Handoff brief

`tools/handoff.py` writes the text a session hands to another: the goal, the command of the reader, what may be changed and what comes back. A session started from outside may run without an approval, so its limit stands in the text and not in a setting of the harness: by default the receiving session may change nothing but its own journal and row. How the brief reaches a session is left to the harness.

### Transcript view

`tools/transcript.py` renders the protocol log of an export of a session as Markdown: every turn with its prompt, what was injected into the session, the text of the agent, the tool calls with the start of their results and the end of the turn. The profile, the tool schemas, the context and the usage are left out and counted; a record that is not known is counted the same way. The wire format is the one of harness B. A transcript stays an evidence source: the view is a way to read it, and not the loading unit of a new session.

### Headless run

`tools/headless.py` names the model a headless session of harness A gets and runs one prompt through its bundled entry. The selection is read from the settings of the application — the selection of the workspace, then the global one, then the configured default — since the entry takes no model as an argument and, as installed, reads none of it. The run happens in the environment of a plain shell and is verified from the log of the application: a new session served by another provider or model than the selection is reported as a random choice, and a continued session keeps the model stored in it. The tool writes no configuration and prints no value of one; what makes the entry take the selection lies in the application and outside the product.

What a run was asked and what it got are told apart. The shell and the writing tools are removed by an argument of the entry unless `--allow-tools` keeps them, and a mode is always given: the removal, and not the mode, is what keeps a run read-only, and both reach a subagent the session starts. The mode the application configured the session with is read from the start event of its log and printed next to the mode given — a difference ends the run with exit code 8, and a missing record is named as one. For a continued session the selection stored in it is read from the session storage of the application, opened for reading alone, and printed next to the current selection; a continued session served by another model than the stored one ends with exit code 5. `--timeout` is the limit of the entry and ends it with exit code 7, together with the processes it started: the entry is held with them from its start — in a job of the system where `os.name` is `nt`, in a session of its own elsewhere — so that the tree is ended as one and the tool is back at the limit, whatever holds the output of the entry; a process that leaves the tree on purpose is left, and the message of the limit says so. The tool comes back at the limit also where the entry cannot be ended: the wait for it is bounded by a grace, and exit code 9 names that case; what the tool holds of the output of the entry is closed where that does not wait for a process outside the tree. The identifier of the session is looked at for what it is before anything is looked up by it: one that is not usable text, including a lone surrogate, is named and verifies nothing. Output uses UTF-8 with replacement for unencodable characters before arguments are parsed; a timeout outside the range accepted by the platform clock is refused with exit code 4 before the entry starts. The limit of a launcher of the tool lies outside the tool and is made the longer one. The log and the session storage are read through layouts that were observed and are not documented interfaces: whatever is not there is named, and nothing is assumed.

### Self-contained skill package

`tools/package_workspace_kit.py` assembles a root `SKILL.md`, the allowlisted Python tools, templates, skill templates and `LICENSE` into a staging directory and a deterministic ZIP. Directory walks accept only Markdown and Python sources and skip secret or cache directories and secret file names. Text files are normalized to LF, and archive metadata and `create_system` are fixed while no compression is used, so identical sources give identical bytes on Windows and Linux. The previous directory and ZIP are replaced only after every source has been read; any failure preserves them and removes staging. The package contains the code needed to make and use a workspace, with no working documents, real sessions, production material, secrets, caches, git metadata or outside links. Its root `SKILL.md` describes the commands an agent may run and limits compatibility to reading the skill format and executing Python. `tests/test_workspace_kit.py` checks the file set and then creates a workspace, registers a project and runs a session from a clean extraction. Uploading or contacting a marketplace is outside the component.

### Roles of a project

A project may state what each side does in it, in `ROLES.md` of its directory or in the file its card names under `Roles`. A heading names a side by a variable its harness sets in a session; `role` says what the side does and `window` a span of the clock inside which it is barred unless a person instructs it directly. The reader prints the sides and names the side whose variable alone is set in the session — or tells that the side is not known when more than one is; the session tool reads the same file before it claims a row and holds a barred side, a side that is not known and a line that cannot be read. The file belongs to the project: it changes while the project runs, and every call reads it again. Nothing is known about a harness beyond the variables the file names.

### Setup of the workspace

`SETUP.md` of a workspace states its environment once: sections with lines that name services, ports, data stores and commands, one section for a project when its environment differs from the others. The reader prints the file, or the section of one project; a line `engine:` names the container engine, which the reader asks for the containers of the machine within a time limit and never as a reason to fail. Nothing is detected and nothing is interpreted; the truth of the file is kept by the sessions that work in the workspace.

## Read path

1. Resolve the project through the registry.
2. Read the project's current local instructions and status.
3. Read relevant session handoffs and linked knowledge.
4. Read what each side does in the project, when it states it, and the side of this session.
5. Read the setup of the workspace — the section of the project, and the containers of the machine.
6. Execute work in the harness and project.

## Write path

1. Update local project state according to project rules.
2. Write the session's evidence-bearing journal.
3. Update only that session's registry entry.
4. Extract durable knowledge with source and verification metadata.

## Concurrency

Session records are independent. Shared indexes need small, re-read-before-write updates initially. If concurrent writers become common, generated indexes or transactional storage can replace hand-maintained tables without changing the card model.

## Open-source constraints

Personal configuration stays outside the public source tree. Tests and documentation use synthetic paths and content. Publication requires an explicit licence decision, a clean-data review, and a reproducible minimal installation path.
