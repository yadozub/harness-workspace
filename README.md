# Harness Workspace

A local-first workspace layer for people working with multiple AI agent harnesses.

The project explores a simple proposition: projects, session handoffs, and durable knowledge should remain available when the user moves between tools. Project files stay in their own repositories; the workspace stores references, concise session state, and verified reusable knowledge.

## Problem

Independent agent sessions lose continuity. Users repeatedly reconstruct project context, ask for fresh summaries, and re-explain standing preferences. Raw transcript sharing would add volume without reliably adding useful knowledge.

## Intended workflow

1. A harness opens a workspace and selects a registered project.
2. The workspace resolves the project's local rules and current status document.
3. The harness records a concise session entry with a goal and next step.
4. At completion, it records the actual result and links durable knowledge.
5. Another harness can continue from the same entry without importing the original conversation.

## Design stage

The current milestone defines and validates the minimum viable workflow across two harnesses. Harness-specific APIs, hooks, and session access are capability questions; they are not assumed to exist.

The active task and the record of each closed card are kept in a local status document, `NEXT_STEP.md`, which is not part of the repository, as little as the cards and the decisions of the project; `docs/architecture.md` holds the proposed design.

## Status reader

One script, the standard library only, resolves the current state of a project from the workspace files:

```sh
python -I tools/status.py --workspace <workspace> --project <id> [--json]
```

It prints the references of the project card, the designated local status document and the latest session handoffs of that project, open sessions first. A missing file and a missing capability end with an explicit error and a non-zero exit code. `fixtures/README.md` describes the synthetic workspace the reader is tested against:

```sh
python -I tools/status.py --workspace fixtures/workspace --project atlas
python -I -m unittest discover -s tests
```

## The reader as a skill

Both observed harnesses discover a skill in `.agents/skills/` of a workspace, so one file lets a session call the reader by name instead of being told the path of the script. Copy `skills/status-reader/` to `<workspace>/.agents/skills/status-reader/` and fill in the two lines under "Places": the absolute path of `tools/status.py` and the workspace folder. A session then asks for `status-reader` with an optional project ID.

## Protocol reminder

A second script reminds a session of the workspace protocol. A harness calls it as three lifecycle hooks, `SessionStart`, `UserPromptSubmit` and `Stop`. It prints one JSON document and always exits with code 0:

```sh
python -I tools/hook.py start  --workspace <workspace> [--session <id>]
python -I tools/hook.py prompt --workspace <workspace> [--session <id>]
python -I tools/hook.py stop   --workspace <workspace> [--session <id>]
```

A harness that passes the event as a JSON document on standard input, instead of variables, is served with `--session -`: the script then reads the session identifier and the directory of the session from the document. Both observed harnesses run the reminder from their user configuration, without a review. For the second one the rule is:

```toml
[[hooks]]
event = "SessionStart"
command = "<interpreter> -I <repository>/tools/hook.py start --workspace <workspace> --session -"
timeout = 20
```

The other two rules are the same with `UserPromptSubmit` and `prompt`, and with `Stop` and `stop`. That harness drops the text a hook prints at `Stop` and acts only on a block, which the reminder never emits; that is why the reminder is delivered at the next prompt and not at stop.

At start it injects the active tasks and the open sessions. At the end of a turn it notes which open rows had their journal change while the turn ran, and prints nothing. At the next prompt it reminds, once, to close such a row, and names the rows. Each run appends a line to `<workspace>/hooks/log.jsonl`. Declared once for a harness, the script acts only in a session whose directory is the workspace or lies inside it; in any other session it ends at once and writes nothing. Whether a harness runs a hook declared in a workspace depends on the harness; see `docs/capability-matrix.md`.

## Privacy and scope

The reference workflow is local and file-based. Public fixtures must be synthetic. Raw conversations, project trees, credentials, and personal data are outside the shared knowledge layer.

## Licence

The project is released under the MIT licence; the text is in `LICENSE`. The code uses the standard library of Python only and contains no third-party code.
