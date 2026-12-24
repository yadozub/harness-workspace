# Task cards

Work is sequential until the project establishes a different concurrency rule. A card is complete only when its acceptance is demonstrated and its result is recorded in `NEXT_STEP.md`.

## HW0.1 — Harness capability matrix

**Goal.** Identify the real integration surfaces of the two harnesses in use.

**Scope.** Filesystem access, local session storage, transcript export, lifecycle hooks, APIs, and ways to invoke a status reader. Inspect documentation and safe synthetic or public examples. Do not expose private sessions or credentials.

**Acceptance.** A matrix distinguishes supported, unsupported, unavailable, and unknown capabilities with a source or reproducible experiment for each claim. It identifies at least one viable two-harness handoff path, including a manual fallback where automation is unavailable.

## HW0.2 — Filesystem status reader

**Depends on:** HW0.1.

**Goal.** Given a workspace and project ID, resolve the project card, read the designated local status document, and return the latest relevant session handoff.

**Acceptance.** A documented command works against synthetic fixtures containing two independent projects and a project group. Missing files and unknown capabilities produce explicit errors. Fixtures contain no personal paths or private data. The implementation choice is recorded before dependencies are introduced.

## HW0.3 — Two-harness handoff proof

**Depends on:** HW0.2.

**Goal.** Start a task in one harness and continue it in another using only the workspace handoff and local project sources.

**Acceptance.** The second harness identifies the project, current local state, previous stop point, and next action without a pasted transcript. Both harnesses leave distinct session records with actual checks. Any manual steps are documented.

## HW0.4 — Public-release readiness

**Depends on:** HW0.3.

**Goal.** Make the validated minimum workflow publishable.

**Acceptance.** A licence and a repository destination are chosen; installation and the demo run from a clean checkout; all examples are synthetic; personal configuration and private material are excluded; documented claims match the demonstrated harness capabilities.
