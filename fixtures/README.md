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
```

Paths follow one rule, the same the reader applies. The local directory is relative to the
workspace directory. Any other relative path is relative to the project directory, so the
registry row for a project reads `AGENTS.md` and `STATUS.md` for files inside that project.

Try it from the project root:

```sh
python -I tools/status.py --workspace fixtures/workspace --project atlas
python -I tools/status.py --workspace fixtures/workspace --project harbor/lighthouse
python -I tools/status.py --workspace fixtures/workspace --project harbor        # exit code 5: a group needs a component
python -I tools/status.py --workspace fixtures/workspace --project castor        # exit code 4: unknown project
```
