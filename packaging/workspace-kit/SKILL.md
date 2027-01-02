---
name: harness-workspace
description: Create and use a local-first workspace for registered projects, status handoffs and session journals. Use when initializing a workspace, reading project state, or opening and closing a work session.
---

# Harness Workspace

This package is self-contained: `SKILL.md`, Python tools, templates and a licence are included. It needs only Python and its standard library, with no downloads or outside repository.

`KIT_PATH` below means the absolute path of the folder that holds this `SKILL.md`. Replace it before running a command.

## Create a workspace

    python -I KIT_PATH/tools/workspace.py init <workspace-dir>

The command creates `AGENTS.md`, `STATUS.md`, registries, templates and two installed skills. Read the generated `AGENTS.md`: it defines the protocol for later work.

## Read the state

    python -I KIT_PATH/tools/status.py --workspace <workspace-dir> [--project <id>] [--json] [--full]

Without a project ID the reader prints active tasks and open sessions. With one it prints the project card, its local status document and the latest handoffs. Report only what the command printed.

## Open a session

    python -I KIT_PATH/tools/session.py --workspace <workspace-dir> start --name <short-name> --goal "<one line>" [--project <id>] [--area "<one line>"] [--next "<one line>"]

Use lowercase letters, digits and hyphens for the name. The command creates a journal, adds an open row to the session registry and puts the task into `STATUS.md`. Write the journal sections yourself.

## Close a session

    python -I KIT_PATH/tools/session.py --workspace <workspace-dir> close --name <short-name> --result "<one line>" --next "<one line>"

The command completes the journal state and the session row and moves the task to the last result. Close only a row opened by this session. If work continues, keep it open.

## Optional project registration

    python -I KIT_PATH/tools/workspace.py add-project <id> --directory <project-dir> --workspace <workspace-dir>

## Write a handoff brief

    python -I KIT_PATH/tools/handoff.py --workspace <workspace-dir> --goal "<one line>" [--project <id>] [--may <path>] [--review] [--out <file>]

## Limits

- Keep production material, credentials and real session logs outside this package.
- An agent must be able to read `SKILL.md` and run Python commands; no other compatibility is implied.
- Project data stays in the workspace the user creates. The package contains no user workspace data.
