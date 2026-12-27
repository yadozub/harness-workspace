---
name: workspace-session
description: Start and close a working session by the protocol of this workspace — claim a journal and a row of the session registry at the start of a task, and close the row at the end. Use when a session begins a task that changes files or brings a decision, and when it finishes.
---

# Workspace session

Do the bookkeeping of the protocol with one command at each end of a task, instead of editing three shared files by hand.

## Places

Both lines are filled in when the skill is installed into a workspace.

- Tool: `TOOL_PATH`, the absolute path of `tools/session.py` of the harness-workspace repository.
- Workspace: `WORKSPACE_PATH`, the folder that holds this skill under `.agents/skills/workspace-session/`.

## Start

When the task is clear, claim the row before the first change to a shared file:

    python -I TOOL_PATH --workspace WORKSPACE_PATH start --name <name> --goal "<one line>" [--project <id>[,<id>...]] [--area "<one line>"] [--next "<one line>"]

- `<name>` is short, in lowercase letters, digits and hyphens: it names the journal and the row.
- The command makes `sessions/<date>-<name>.md` from the journal template of the workspace with its header lines filled in, appends a row in the open state to `sessions/INDEX.md` and puts the task into the active tasks of `STATUS.md`. It prints the path of the journal.
- Then write the journal yourself as the work goes; its sections are in the template. `AGENTS.md` of the workspace holds the rules that apply on top.

## Close

When the result, the checks and the next step are in the journal and no question stays open:

    python -I TOOL_PATH --workspace WORKSPACE_PATH close --name <name> --result "<one line>" --next "<one line>"

- The command sets the row to the completed state with its result and next step, sets the state line of the journal and moves the line of `STATUS.md` that points at the journal from the active tasks to the last result.
- A text is one line without a table bar.
- When the work continues in a later prompt, do not close the row.

Report the path of the journal at the start and the closed row at the end. Do not change the rows of other sessions.
