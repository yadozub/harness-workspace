---
name: status-reader
description: Show the current state of a registered project of this workspace — its card, its local status document and the latest session handoffs — by calling the status reader. Use when a session starts work on a project, continues a handoff, or is asked what comes next.
---

# Status reader

Resolve the state of a project from the workspace files with the status reader, instead of reading the registries by hand.

## Places

Both lines are filled in when the skill is installed into a workspace.

- Reader: `READER_PATH`, the absolute path of `tools/status.py` of the harness-workspace repository.
- Workspace: `WORKSPACE_PATH`, the folder that holds this skill under `.agents/skills/status-reader/`.

## Use

Run the reader from a shell:

    python -I READER_PATH --workspace WORKSPACE_PATH [--project <id>] [--json] [--full]

- Without `--project`, the reader prints the active tasks and the open sessions of the workspace.
- With `--project <id>`, it prints the card of the project, its local status document and the latest handoffs, open sessions first. A component of a group is written as `group/component`.
- The argument of this skill, if any, is the project ID.
- An unknown project ends with a non-zero exit code and lists the registered ones.

Report what the reader printed: the project, the current card or next step, the latest stop point and the next action. Do not describe a state that the reader did not print.
