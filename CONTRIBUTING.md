# Contributing to Noir Company

Thanks for wanting to help. Noir Company is a personal, source-available
project (All Rights Reserved — see [`LICENSE`](LICENSE)), so the bar is
simple: **small, safe, well-tested changes that keep the fence intact.**

## Before you start

- Read [`POLICY.md`](POLICY.md). It is the rulebook every agent runs
  under, and contributions must never weaken it.
- For anything bigger than a typo fix, open an issue or a
  [Discussion](https://github.com/SofyanEkaFebriyanto/noir-company/discussions)
  first so we don't duplicate work.

## Setup

Python 3.12+, zero external dependencies (standard library only):

```bash
git clone https://github.com/SofyanEkaFebriyanto/noir-company.git
cd noir-company
python3 server.py                                   # http://127.0.0.1:8096 (mock lane)
python3 -m unittest discover -s tests -v            # full suite — 154 tests
```

The default `config.json` uses a `mock://` LLM lane, so everything runs
end-to-end with no API key.

## Ground rules (non-negotiable)

These exist because the live system holds real tokens, keys, and personal
data. PRs that break them will be closed:

1. **Never commit secrets.** `config.local.json`, tokens, API keys, and
   `data/` are gitignored — keep them that way. Keys are referenced by
   env var name (`api_key_env`), never values.
2. **Never commit live agent memory.** `agents/*/MEMORY.md` in the repo is
   a seed; the living copy on the production server must never be
   overwritten by a deploy or a PR.
3. **Never weaken the fence.** The 4-kind approval gate, token scopes
   (boss-only `decide_approval`), executor allowlist/sandbox, budget hard
   stops, and audit logging are load-bearing. Changes here need tests
   proving the gate still holds.
4. **No new runtime dependencies** without prior discussion. The
   stdlib-only design is intentional.
5. **Facts before claims.** Numbers and external facts need checkable
   sources — in code comments, PR descriptions, and agent output alike.

## Making a change

1. Fork, branch from `main`: `feat/<short-name>`, `fix/<short-name>`.
2. Keep the change scoped; match the existing style (`core/` modules,
   dataclasses, `unittest` — no new test framework).
3. Add or update tests. Every phase ships with unit + hardening + e2e
   coverage (`tests/test_hardening_fase*.py`, `tests/test_e2e.py`) —
   follow that pattern.
4. Run the full suite and make sure it's green:

   ```bash
   python3 -m unittest discover -s tests -v
   ```

5. Update [`CHANGELOG.md`](CHANGELOG.md) under `[Unreleased]`.
6. Open a PR using the template: what changed, why, what you tested, and
   — if it touches approvals, executor, auth, or budgets — how you
   verified the fence still holds.

Commit style follows the existing history: `feat:`, `fix:`, `test:`,
`docs:`, `hardening:` prefixes with a short imperative summary.

## Agent profiles

New or modified divisions live in `agents/<division>/` with `agent.json`
(name, heartbeat, budget, `active_v1`), `IDENTITY.md`, `SOUL.md`, and
`MEMORY.md` (seed only). Wake-ups (`active_v1: true`) are a boss decision —
propose, don't flip.

## Licensing of contributions

By submitting a pull request or other contribution, you grant the
maintainer a perpetual, irrevocable, worldwide, royalty-free license to
use, modify, incorporate, and redistribute your contribution as part of
this project, while retaining your own copyright in it. See
[`LICENSE`](LICENSE). If that doesn't work for you, please discuss before
submitting code — documentation and ideas are just as welcome.

## Code of Conduct

Participation is governed by [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
Be kind, be specific, assume good intent.
