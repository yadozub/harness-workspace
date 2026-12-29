# Fixtures

A synthetic workspace for the status reader. Nothing in it is real: no personal path, no private data.

```text
fixtures/
  workspace/                 the shared workspace
    projects/INDEX.md        registry: atlas, borealis and the harbor group
    projects/*.md            the three project cards
    sessions/INDEX.md        six session rows, two of them open
    sessions/*.md            their journals
  projects/
    atlas/                   independent project: the card names the status document
    borealis/                independent project: the card is silent, the registry names it
    harbor/lighthouse/       component of a group
    harbor/pier/             component of a group
  wire/                      synthetic protocol logs for the view of an export
    main.jsonl               two turns: a tool call with a command, one with arguments, a result that is an error
    helper.jsonl             the log of a second agent
```

Paths follow one rule, the same the reader applies. The local directory is relative to the
workspace directory. Any other relative path is relative to the project directory, so the
registry row for a project reads `AGENTS.md` and `STATUS.md` for files inside that project.

The protocol logs follow the shapes of the wire protocol 1.5 of harness B (B-E16 in the
capability matrix) with values made up for the fixture: a system prompt of one line, no
tool schema, no name of a harness, a product or a model. The tests make an export of a
harness from them, with a manifest and a log that must not reach the view.

Try it from the project root:

```sh
python -I tools/status.py --workspace fixtures/workspace --project atlas
python -I tools/status.py --workspace fixtures/workspace --project harbor/lighthouse
python -I tools/status.py --workspace fixtures/workspace --project harbor        # exit code 5: a group needs a component
python -I tools/status.py --workspace fixtures/workspace --project castor        # exit code 4: unknown project
python -I tools/transcript.py fixtures/wire/main.jsonl
```
