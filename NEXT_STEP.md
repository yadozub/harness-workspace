# Next step

**Current card: none. The milestone HW0 is complete: HW0.1 to HW0.4.**

Next cards are not defined yet. Candidates, to be agreed before work starts, come from the open items of the capability matrix: a hook for harness B, behind a separate safe experiment; one `SKILL.md` that works in both harnesses; an export of a transcript; whether a handed-off session can be created without approvals on every tool call.

Known constraint: only a session of harness B can be started from outside (B-E11, B-E12). The opposite direction stays manual until an external entry into harness A is found.

## Record of HW0.4

- Ran: an inventory of the project (text files only, imports from the standard library alone, no notice of somebody else's rights); a comparison of `LICENSE` with the SPDX reference, word for word; the documented commands from a clean copy of the tree; after the publication, a clone of the published repository into an empty temporary directory.
- Result: the MIT licence (`LICENSE`, D6) and one public repository (D7) on the branch `main`. The hosting service shows one commit and detects the licence as MIT. The clone from it passes 43 tests, `OK`, and the documented commands of the reader and of the reminder.
- Added for this card: `tests/test_release.py`, three guards. Only the standard library and the project are imported; no file carries a notice of somebody else's rights; no path of one machine lies outside the fixtures.
- Manual steps: the licence, the name of the repository, the hosting and the instruction to commit were decisions outside a session. The name was chosen after a consultation of two harnesses, which added the availability of the name as a criterion. The repository was created empty by hand; a session made the local repository, the commit and the push after the address was given.
- Not done: the description of the repository is empty. The publication was made from the first commit; the records of this card follow in a later commit.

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
