# Next step

**Current card: HW0.4 — Public-release readiness (not started).**

HW0.1, HW0.2 and HW0.3 are complete.

**Acceptance (HW0.4).** A licence and a repository destination are chosen; installation and the demo run from a clean checkout; all examples are synthetic; personal configuration and private material are excluded; documented claims match the demonstrated harness capabilities (`TASKS.md`). The licence and the destination are decisions outside a session; a session can prepare the choice.

Progress, 2026-12-24:

- Licence: chosen. The MIT licence, `LICENSE`, word for word as the SPDX reference except the copyright line (D6 in `docs/decisions.md`).
- Installation and demo: run from a clean copy of the project tree in an empty temporary directory. 43 tests, `OK`; the reader by the documented command and from another working directory. A clean checkout from a repository waits for the destination: no repository exists yet, and nothing was committed or published.
- Third-party content: none. An inventory found text files only, with imports from the standard library alone and no notice of somebody else's rights. Three tests in `tests/test_release.py` keep it that way and reject a path of one machine outside the fixtures.
- Repository name: chosen, `harness-workspace`, the current name of the project, so nothing needs a new name. The criteria were agreed with a second harness, which added one: the availability of the name. Checked on the package index (`https://pypi.org`) and by a web search: the name is free there; the phrase is in use in the documentation of harnesses, as is the alternative `handoff-layer`.
- Open: the address of the repository and the instruction to commit. Chosen: a public repository on a Git hosting service under a personal account. No repository exists yet, and nothing was committed or published.

Known constraint: only a session of harness B can be started from outside (B-E11, B-E12). The opposite direction stays manual until an external entry into harness A is found.

## Record of HW0.3

- Ran: a new session of harness B, created through the local server with a brief of 1100 characters and no transcript. The brief named the workspace and the two commands of the reader; the project, the current card, the stop point and the next action came from the output of `tools/status.py`.
- Result: the session named the project, the current card HW0.3, the stop point and the next action from the output of the reader, ran `python -I -m unittest discover -s tests` in the project (40 tests, `OK`), wrote its own journal and its own row in the session registry, and changed no file of the project. A session of harness A then found that row with the reader, re-ran the tests (40, `OK`) and closed the card. This is also the first run of the reader and of the tests in harness B.
- Manual steps: twenty-two tool approvals inside the handed-off session, each given by the calling session (B-E12). The session also replaced the line of the shared task in the status file of the workspace instead of adding a line of its own; the replacement was approved because it described the shared task and removed nothing.
- Not exercised: a handoff from harness B to harness A through an external entry, because none exists; the hook of harness B.

Known constraint: only a session of harness B can be started from outside (B-E11). The opposite direction stays manual until an external entry into harness A is found.

## Record of the lifecycle hook

- Ran: `python -I -m unittest discover -s tests` — 40 tests, all passing: 24 for the reader, 15 for the hook and 1 against names in the project. The hook by hand: a valid document and exit code 0 on the synthetic workspace; exit code 0 and no document with a wrong argument, without the reader, and for a session of another directory.
- Result: `tools/hook.py`. The hook runs in the real workspace from the user configuration of harness A (`SessionStart` and `Stop`, process hooks).
- Verified in the harness: two new sessions in the real workspace found the injected summary and quoted its lines; the log of the script holds a start and a stop line for each (A-E10 in the matrix).
- Path taken: a declaration in the configuration of the workspace stayed blocked until a person trusts it in the settings of the application (A-E9). After an explicit authorization the same hooks were declared in the user configuration, which runs without a review, and the script now acts only in a session whose directory is the workspace or lies inside it. The declaration in the workspace was removed.
- Found by a review from a second harness and fixed: the import of the reader and the parsing of the arguments ended with another exit code on an error. Both are inside the guarded paths now and have tests.
- Not verified: the reminder at stop in a real session that touched an open row — it is covered by tests only. The review in the settings of the application was never exercised.

## Record of HW0.2

- Ran: `python -I -m unittest discover -s tests` — 21 tests at the time of the record, all passing (the reader has 24 now). The documented command on the synthetic workspace in text, JSON and error forms. The same command, read only, against a real workspace: an independent project, a project group asked without a component (exit code 5), a component of that group, and a project with a 1623-line status document.
- Result: `tools/status.py`, `fixtures/`, `tests/test_status.py`, decision D4.
- Found by the tests and fixed: a card field was looked up under one label only, and a registry cell with prose around a file name was taken for a path. Both are covered by tests now.
- Not exercised at the time: the reader had run from harness A only. Its first run from harness B is recorded under HW0.3.

## Record of HW0.1

- Ran: filesystem read and write in the shared workspace and in this project; the session tools of harness A; metadata inspection of both harness storage layouts; read-only calls to the local server of harness B; creation and deletion of three empty sessions of harness B without a prompt; one handoff session with a brief submitted through that server (B-E11).
- Result: `docs/capability-matrix.md`.
- Not exercised: transcript export, hooks, a project-owned MCP server, skills, subagents, automation.
- Follow-up completed: a session inside harness B confirmed startup `AGENTS.md` injection and both Bash session variables, and reviewed the export surface. Actual transcript export remains unexercised; export by the command-line tool is documented but `kimi` is absent from `PATH`, while Markdown export in the desktop application remains unknown. See B-E8 to B-E10 in the matrix.
