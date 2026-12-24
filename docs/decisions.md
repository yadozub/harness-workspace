# Decisions

New entries are appended. A superseded decision remains linked to its replacement.

## D1 — Local-first files are the baseline

**2026-12-24.** The workspace must remain useful when a harness offers filesystem access but no session API or lifecycle hooks. Registries, status references, journals, and knowledge cards therefore have a file-based representation. Richer integrations automate the same model rather than defining it.

The cost is reliance on agent compliance when no hook exists. The benefit is a testable product before harness-specific integration is available.

## D2 — Harness capabilities are explicit and evidence-based

**2026-12-24.** Harnesses differ in session storage, exports, hooks, APIs, and permissions. An adapter declares its capabilities and evidence. Unsupported and unknown are valid states. A feature built on an unverified capability is not accepted.

This prevents a demo against one harness from becoming an unsupported promise about all harnesses.

## D3 — Handoffs contain distilled state, not raw conversation

**2026-12-24.** A session handoff stores the goal, actual outcome, stop point, next step, and links to evidence. Raw transcripts remain in their source harness. Durable knowledge is extracted separately and carries verification metadata.

The tradeoff is deliberate extraction work at session boundaries. The gain is lower context volume and a clear distinction between evidence, current state, and reusable knowledge.

## D4 — The first status reader is one dependency-free script

**2026-12-24.** The status reader of HW0.2 is a single Python script that uses only the standard library and is called from a shell: `python -I tools/status.py --workspace <dir> --project <id>`. It reads the workspace files as they are: the project registry, a project card, the local status document the card designates, and the session registry. Python was chosen because both observed harnesses can run it from their shell tool and it is present on the observed machine. No library is added, so there is no dependency to confirm. The choice was approved the same day.

The script parses Markdown written by hand and finds columns and fields by their labels, in the original wording and in English. The cost is that a renamed label or a changed layout breaks it; the tests and the explicit errors exist to reveal that. The benefit is a reader that works today, in both harnesses, with nothing to install. A structured registry can replace the parsing later without changing the command.

## D5 — The protocol reminder never blocks a session

**2026-12-24.** The reminder is one script, `tools/hook.py`, called by a harness as a `SessionStart` and a `Stop` hook. It resolves the workspace with the status reader of D4, prints one JSON document for the harness and always exits with code 0: with an unreadable workspace, with a missing reader and with wrong arguments. It changes no file of the protocol. Its own state stays in `<workspace>/hooks/`: one log line per run, for a later review, and one small marker per session that holds the first start time, under a hash of the session identifier. The hook is declared in the user configuration of a harness, which runs it in every workspace without a review, so the script checks the directory of the session itself and stays silent outside the workspace.

The cost is that the reminder depends on a capability a harness may not grant: a hook declared in the configuration of a workspace stayed blocked until it was trusted in the settings of the application (`docs/capability-matrix.md`, A-E9). The benefit is that a missing or failing reminder costs a session nothing, and the log shows whether it ran at all. Two sessions of the real workspace received the summary (A-E10). A review from a second harness found two paths that ended with another code, the import of the reader and the parsing of the arguments; both are closed and covered by tests.

## D6 — The project is published under the MIT licence

**2026-12-24.** The project uses the MIT licence. The text is in `LICENSE`, word for word as the SPDX reference, with one copyright line. The licence file is the only place that names a person; the rule of impersonal code and documentation holds in every other file. The choice was free: an inventory on the same day found no third-party code and no dependency, only text files with imports from the standard library. A test now keeps it that way.

The alternative was a BSD licence. It differs in wording and in a clause that protects the names of the authors, which an impersonal project does not need. The cost of any permissive licence is that it grants no patent right and gives no warranty; the benefit is a short text that is understood everywhere and lets anybody use, change and redistribute the project.

D10 adds a second file that names a person.

## D7 — One public repository holds the published project

**2026-12-24.** The published project lives in one public repository, `https://github.com/yadozub/harness-workspace`, on the branch `main`. It holds the product only: scripts, tests, fixtures and documents. The workspace the project was made in stays outside it, because it holds local paths and session journals. A commit and a publication are made only on an explicit instruction.

The cost is that the published documents can lag behind the working tree between instructions. The benefit is one place that anybody can clone, with a clean checkout that passes the tests.

## D8 — The reader is invoked through one skill

**2026-12-24.** The repository ships a skill, `skills/status-reader/SKILL.md`, that both observed harnesses discover from `.agents/skills/` of a workspace. It carries two values filled in at installation: the absolute path of the reader and the folder of the workspace. The template in the repository keeps placeholders.

The alternative was a skill that finds the reader by itself, through a directory variable of a harness or a copy of the script next to the skill. The variable differs between harnesses, and a copy would have to follow every change of the reader. Two lines filled in by hand cost little and work the same way in both harnesses.

## D9 — Working documents stay out of the repository

**2026-12-24.** The working documents of a checkout are not part of the repository: `TASKS.md`, the cards of the work in progress, and `NEXT_STEP.md`, the record of the cards — the active card and, for each closed card, what was run, the result, the manual steps and what was not exercised. Both are ignored by the version control of the project. The repository holds the product only, as D7 says: scripts, tests, fixtures and the documents that explain them. The decision came the same day as an explicit instruction, after both files had been published in two commits.

The alternative was to publish the working documents with the product, so that a reader of the repository sees the cards and how each was closed. The cost of that is a commit after every closed card, for files that describe one installation while the repository is meant for any. The cost of the decision is that a clean checkout has neither file until a session of that checkout creates them, and that the card identifiers quoted in the documents of the repository are explained only locally. The records of the first cards stay readable in the history of the repository.

## D10 — The dedication names one person

**2026-12-24.** The project carries a dedication, `DEDICATION`, in the words it was given: a heading and two lines in Latin that name the person the project is dedicated to. With `LICENSE` (D6) it is the only file that names a person. The text was given for a file of the repository or for its first commit. The file was chosen: the first commit was already published, and a dedication in it would mean rewriting the history of the repository, which is a separate decision.

The alternative was to keep the rule of D6 without a second exception. The cost of the decision is that the published repository names one more person; the benefit is that the dedication is part of the repository as it was given. The guard against names reads files with a suffix and reads neither this file nor the licence, so it needed no change.

## D11 — A handed-off session starts in `yolo`

**2026-12-24.** A session of harness B that a calling session creates in the workspace for a handoff starts with `agent_config.permission_mode` set to `yolo`: routine edits and commands run without an approval, and risky actions, questions and plans still ask. The decision came the same day as an explicit grant, after one handoff had needed twenty-two approvals (B-E12). `auto`, where nothing asks and the built-in guards are off, is not granted, and a session that is not created for a handoff is not covered.

The alternative was to keep `manual` and to answer every call, which worked but cost one approval per tool call. The cost of the decision is that a handed-off session runs file writes and shell commands without a review, so the brief of a handoff names what the session may change. The benefit is that a handoff needs no attendant. B-E17 shows the mode at work for two read-only calls; that a risky action still asks is documented, not exercised.
