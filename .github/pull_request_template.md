## What & why

<!-- One or two sentences. Link the issue/discussion if there is one. -->

## Type

- [ ] feat
- [ ] fix / hardening
- [ ] test
- [ ] docs

## Fence check

<!-- Does this touch approvals, executor allowlist, token scopes, budgets,
     or secrets handling? If yes, explain how POLICY.md still holds.
     Write "N/A" if it doesn't. -->

## Tests

- [ ] `python3 -m unittest discover -s tests -v` is green
- [ ] New behaviour has tests (unit + hardening/e2e where relevant)

## Rules acknowledged

- [ ] No secrets, `config.local.json`, `data/`, or live `agents/*/MEMORY.md` content in this PR
- [ ] `CHANGELOG.md` updated under `[Unreleased]`
