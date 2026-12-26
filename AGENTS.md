# Harness Workspace — agent rules

## Read first

1. `NEXT_STEP.md`, the local status document of this checkout — current work and its acceptance. It is kept out of the repository; a clean checkout has none until work starts.
2. `docs/architecture.md` — product boundaries and components.
3. `docs/decisions.md`, the decisions of this checkout and their reasons. Also kept out of the repository.
4. `TASKS.md`, the cards of this checkout — the whole card being worked on. Also kept out of the repository.

## Working principles

- Keep the core local-first and usable through files alone.
- Describe a harness capability only when documentation or an experiment supports it. Unknown support remains unknown.
- Adapters expose explicit capabilities; an absent capability is a supported outcome.
- Never include personal paths, private session content, secrets, customer material, or real user data in public examples and fixtures.
- Keep code and documentation impersonal: no names of people, organizations, products, models or roles. Technical identifiers such as paths, commands, variables and addresses stay, so that claims can be reproduced.
- Two files are the exceptions: `LICENSE` names the copyright holder, as a licence has to, and `DEDICATION` names the person the project is dedicated to. Neither text is changed. No other file names a person.
- Keep projects distributed. Store references and distilled knowledge instead of copying project trees.
- Prefer the smallest implementation that proves the current card. Confirm a library before adding it and record the reason for a new dependency.
- Code changes need reproducible checks. A harness integration needs a real end-to-end check or an explicit unverified status.
- Do not commit or publish without an explicit instruction to do so.
- Keep working documents out of the repository: the cards, the status document and the decisions stay in the checkout and are ignored.

## Task evidence

Each completed card records what was run, the actual result, remaining limitations, and the next card. Claims about one harness must not be generalized to another without evidence.
