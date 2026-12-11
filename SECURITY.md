# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 1.0.x | ✅ |
| < 1.0.0 | ❌ (pre-release history) |

## Reporting a vulnerability

Please **do not** open a public issue for security problems. This project
runs a live system that holds API keys, access tokens, and personal data,
and several of its components (approval gates, executor sandbox, token
scopes) are security-critical by design.

Report privately through GitHub:

1. Preferred: **Private Vulnerability Reporting** (Security tab →
   "Report a vulnerability") if enabled on the repository.
2. Otherwise, contact the maintainer privately via their GitHub profile:
   [@SofyanEkaFebriyanto](https://github.com/SofyanEkaFebriyanto).

Please include:

- What the issue is, and which component is affected
  (auth/token scopes, approval queue, executor/sandbox, LLM lanes,
  MCP endpoint, budget/audit, static UI)
- Steps to reproduce, or a minimal proof of concept
- Impact assessment: what an attacker could do with it
- Your suggested fix, if you have one

**Never include real tokens, API keys, or production credentials in a
report.** Redacted values and token names are enough.

## What to expect

- Acknowledgement as soon as practical.
- Fixes land as regular commits with hardening tests (the suite includes
  `test_hardening*.py` per phase); security-relevant changes are called
  out in `CHANGELOG.md` without exploit details until patched.
- Credit is given in the changelog unless you prefer otherwise.

## Scope notes for reporters

- The production instance at `company.noirstudio.web.id` requires a token
  for all API routes except `GET /api/health`. Please do not test against
  the live instance beyond checking that unauthenticated routes behave as
  documented — test against your own local copy (`python3 server.py`,
  mock lane).
- `config.local.json` and live `agents/*/MEMORY.md` are intentionally
  absent from this repository. Their absence is expected, not a finding.
