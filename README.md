<div align="center">

# Noir Company

**A private AI company with 18 real division heads.** Autonomous agents that
talk to each other, delegate work, execute real tasks in a fenced sandbox —
and stop for the boss before anything sensitive happens.

[![Release](https://img.shields.io/github/v/release/SofyanEkaFebriyanto/noir-company)](https://github.com/SofyanEkaFebriyanto/noir-company/releases/tag/v1.0.0)
[![Tests](https://img.shields.io/github/actions/workflow/status/SofyanEkaFebriyanto/noir-company/tests.yml?branch=main&label=tests)](https://github.com/SofyanEkaFebriyanto/noir-company/actions/workflows/tests.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-All%20Rights%20Reserved-lightgrey)](#license)
[![Status](https://img.shields.io/badge/status-v1.0.0%20live-success)](#status)

[Live company](https://company.noirstudio.web.id) ·
[Features](#features-by-phase) ·
[The 18 divisions](#the-18-divisions) ·
[Quickstart](#quickstart) ·
[Architecture](#architecture) ·
[API & MCP](#api--mcp) ·
[Safety model](#safety-model) ·
[Community](#community)

</div>

> **Noir Company is a personal system, not a SaaS product.** It is one
> operator's private AI company — 18 division heads, each a real autonomous
> agent with its own identity, memory, budget, and LLM lane — built to help
> with every digital task its owner has. It runs 24/7 on a home server and
> is source-available here for reference, learning, and discussion.

---

## Status

**v1.0.0 is live** at [company.noirstudio.web.id](https://company.noirstudio.web.id)
since 2026-12-09 (production runs on an STB via a Cloudflare Tunnel; see
[`docs/deploy.md`](docs/deploy.md)). All API endpoints require a token
except `GET /api/health`; the static UI shell is public but serves no data.

## Why this exists

Most multi-agent demos are chatbots talking in circles. Noir Company was
built the other way around — as a *company*:

- **Real division heads, not personas in a prompt.** 18 agents, each with
  `IDENTITY.md`, `SOUL.md`, `MEMORY.md`, a heartbeat, a daily budget, and
  its own LLM lane. Five are active in v1; the rest are seeded and wake up
  as their work arrives.
- **Autonomy with a hard fence.** Agents wake on their own, brief each
  other, delegate tasks, write drafts, and run technical commands — inside
  an allowlist sandbox with a clean environment and hard limits.
- **Four things an agent may never do alone:** spend money, send anything
  externally, delete, or touch customer data. Those always stop at an
  approval queue that only the boss can decide ([`POLICY.md`](POLICY.md)).
- **Everything is auditable.** Append-only audit log, per-agent budgets
  with hard stops, and a kill switch that actually kills running processes.

The concept draws on durable-teammate agents (Grok Bot), portable agent
profiles briefed over MCP (muse4ai), org-chart/budget/heartbeat patterns
(Paperclip), and policy-gateway-before-action designs (OpenBot) — see the
[design doc](docs/superpowers/specs/2026-12-09-noir-company-design.md).

## Features by phase

| Phase | What shipped |
|---|---|
| **0 — Foundation** | 18 division profiles + seed, company `POLICY.md`, SQLite schema, append-only audit log, inter-agent message bus with turn caps, hard-stop budgets (per-agent + global, 07:00 WIB reset), priority LLM queue with backoff, autonomous heartbeat loop with anti-loop guards, structured action parser, token-scoped HTTP API (boss/manager) with rate limiting, dashboard UI (org chart, threads, audit, kill switch) |
| **1 — Work, fenced** | Per-division LLM lanes with per-provider queues, task board with agent delegation and anti-loop rules, tiered read tools (root allowlist, anti-SSRF) and write tools (per-division tiers, folder locks), the locked 4-kind approval queue, 07:05 WIB morning digest to the boss thread |
| **2 — Technical execution** | Sandbox runner (clean env, hard limits), `run_command` with allowlist + argv validation, out-of-allowlist commands run once via boss approval bound to the exact argv fingerprint, registered project folders for read/write/execute, kill switch terminates in-flight executions |
| **3 — Manager interface** | MCP endpoint (JSON-RPC 2.0 over HTTP) with token-scoped tools for an external manager agent, company goals in bounded agent context, REST parity for every MCP tool, managers can brief and monitor but **cannot** decide approvals, top up budgets, or wake agents — those gates are boss-token only |
| **Discussions** | Internal discussion mode: 2–6 division heads + a moderator, 1–3 rounds of turn-taking, moderator closes with a conclusion that can become a task directly. Start it from the UI, REST `/api/discussions`, MCP `start_discussion`, or an agent action |
| **Company brief** | The boss just writes a brief (`POST /api/briefs`, MCP `brief_company`, or the UI form): participants are auto-selected adaptively from active divisions by relevance to the brief, round 1 is proposals, round 2 is critique, the moderator's conclusion **must** become a task, the owner executes, and the moderator reviews the result against the original brief (max one revision) before the final report to the boss |
| **Telegram gateway** | Optional group channel (`core/telegram.py`, off by default): the boss runs `/brief …` for a company discussion or `/task <division> …` for a direct assignment in a registered group; the bot posts every discussion turn, the conclusion, and task results back to the group. Plain messages are ignored; approvals and the kill switch stay dashboard-only ([`docs/telegram.md`](docs/telegram.md)) |
| **External Muse discussion** | One Muse account per division, each looping on `discussion_wait` over MCP with its own division token: a plain boss message in the dedicated Telegram group opens a discussion among the relevant Muse accounts (proposals → critique → moderator conclusion → owner executes → moderator review → final report in the group). Internal lanes are not actors in external discussions ([spec](docs/superpowers/specs/2026-12-13-noir-muse-mcp-discussion-design.md), [bootstrap](docs/muse-bootstrap.md)) |

## The 18 divisions

Every division is a folder under [`agents/`](agents/) with `agent.json`,
`IDENTITY.md`, `SOUL.md`, and `MEMORY.md`. ⭐ = active in v1.

| Division | Head | Focus |
|---|---|---|
| ⭐ Research | Sinta | verified tech/AI intel, providers, competitors — every finding with a checkable source |
| ⭐ Engineering | Rendra | technical projects: research, design review, code/doc drafts, diagnosis |
| ⭐ Product | Laras | goals & priorities, deadlines, decision records, progress summaries |
| ⭐ Marketing | Nadia | personal branding, content ideas, drafts, content calendar |
| ⭐ Finance | Faris | macro briefing, IDX watchlist, dividend calendar, gold — education only, never trade signals |
| Academic | Arif | learning & school support (mentor mode first) |
| Design | Dewi | visual design direction |
| Game Development | Gita | game projects |
| GIS | Gilang | geospatial work |
| Healthcare | Hana | health-domain tasks |
| Paid Media | Pandu | paid campaigns |
| Project Management | Kirana | delivery tracking |
| Sales | Sari | sales pipeline |
| Security | Bimo | security review |
| Spatial Computing | Surya | XR / spatial systems |
| Specialized | Damar | specialist/one-off briefs |
| Support | Rina | support queue |
| Testing | Tania | QA & verification |

## Architecture

Pure Python standard library — no web framework, no external runtime
dependencies. `server.py` is an HTTP API + static UI + scheduler + LLM
queue; all domain logic lives in `core/`.

```mermaid
flowchart TB
    Boss[Sofyan — Boss<br/>UI + boss token] -->|REST / API| Server
    Manager[External manager<br/>Muse via MCP] -->|POST /mcp| Server
    Server[server.py<br/>HTTP API · UI · scheduler]
    Server --> Core[core/ — tasks · bus · approvals<br/>executor · discussions · goals]
    Core -->|priority queues, per-division lanes| LLM[LLM lanes<br/>9Router / any OpenAI-compatible endpoint]
    Core -->|sandbox: allowlist, clean env, hard limits| Exec[Technical execution]
    Core --> DB[(SQLite<br/>audit log · tasks · threads)]
    Core --> Agents[agents/ — 18 division profiles<br/>IDENTITY · SOUL · MEMORY]
    Core -->|07:05 WIB digest + approval reminders| Boss
```

Repository layout:

```text
server.py            HTTP API + static UI server + scheduler wiring
core/                domain logic (19 modules: llm, tasks, bus, approvals,
                     executor, mcp, discussions, goals, digest, …)
agents/<division>/   agent.json + IDENTITY.md + SOUL.md + MEMORY.md (×18)
static/              dashboard UI (index.html, app.js, style.css)
tests/               154 unittest tests — units, hardening, e2e
docs/                deploy.md, mcp.md, telegram.md, design specs & phase plans
tools/               seed_agents.py, run.sh
POLICY.md            the non-negotiable company rules (read this)
DESIGN.md            dashboard visual system (tokens, components, rules)
config.json          public config (mock lane by default)
config.local.json    production secrets — gitignored, never commit
```

## Quickstart

Requires Python 3.12+. No dependencies to install — standard library only.

```bash
git clone https://github.com/SofyanEkaFebriyanto/noir-company.git
cd noir-company

python3 server.py          # serves on http://127.0.0.1:8096 (config.json)
python3 -m unittest discover -s tests -v   # 154 tests
```

Out of the box the LLM lane is `mock://` / `mock`, so the whole system —
task board, delegation, discussions, approvals — runs end-to-end without
any API key. To use a real model, point the lane at any
OpenAI-compatible endpoint (production uses a local 9Router gateway).

## Configuration

`config.json` (committed, safe defaults):

```json
{
  "port": 8096,
  "lane": { "url": "mock://", "model": "mock", "api_key_env": "", "fallback_urls": [] }
}
```

Production config lives in `config.local.json` (**gitignored — never commit
it**): lane URL/model, per-division lanes, executor allowlist,
`project_roots`, and token hashes. API keys are referenced by environment
variable name (`api_key_env`), never stored in the repo. See
[`docs/deploy.md`](docs/deploy.md) for the full production layout
(systemd user service on the STB, Cloudflare Tunnel ingress, lane keys in
`~/.config/noir-company/env`, chmod 600).

Per-division lanes (Phase 1): add a `lanes` map — one entry per division,
`{"url": "...", "model": "...", "api_key_env": "NC_LANE_<DIVISION>"}`.
Divisions without an entry use the global lane; queues are separate per
lane, so different providers run in parallel.

```json
{ "exec": { "enabled": true, "timeout_s": 60,
            "allowlist": ["python3", "node", "git", "ls", "cat", "head", "tail", "wc", "grep", "find"] },
  "project_roots": [] }
```

`project_roots` is empty by default — no project folder is open to agents
until the boss registers one. Commands outside the allowlist run exactly
once, only after boss approval of their exact argv fingerprint.

## API & MCP

REST surface (`/api/*`, boss or manager token; `GET /api/health` is open):
agents, tasks, threads, approvals, goals, discussions, executor panels,
kill switch. Full endpoint behaviour is exercised by the test suite.

MCP for external managers — `POST /mcp`, JSON-RPC 2.0 over HTTP, no
session, `Authorization: Bearer <manager-token>`
([`docs/mcp.md`](docs/mcp.md)):

| Tool | What it does |
|---|---|
| `company_status`, `list_agents`, `agent_profile` | read the company (profile excludes memory) |
| `brief_agent` | send a task to a division head — they wake immediately |
| `brief_company` | send one brief to the whole company — adaptive participant selection, phased discussion (proposals → critique), mandatory concluding task, moderator review of the result |
| `read_thread`, `list_tasks`, `task_report` | monitor work |
| `list_approvals` | read the approval queue (managers cannot decide) |
| `start_discussion`, `list_discussions`, `discussion_report` | run/monitor internal multi-agent discussions |

`decide_approval` is registered **only** for the boss token. No manager
token — and no LLM — can approve spending, external sends, deletions,
kill-switch actions (403 for managers), budget top-ups, or agent wakes.

```bash
curl -s https://company.noirstudio.web.id/mcp \
  -H "Authorization: Bearer $NC_MANAGER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{
        "name":"brief_agent",
        "arguments":{"division":"research","title":"AI trends this week",
                     "description":"3 trends, verified sources"}}}'
```

## Safety model

The fence is the product. [`POLICY.md`](POLICY.md) is loaded into every
agent's context and applies to all 18 divisions, no exceptions:

- **4 locked kinds** — money, external sending, deletion, customer data.
  Affected actions halt and wait for explicit boss approval, whoever asked
  (including another agent).
- **Budget is a hard brake.** Daily per-agent and global caps; when the
  budget is gone, agents sleep. Nobody routes around it.
- **Executor sandbox** — clean environment, allowlist, argv validation,
  output caps, deny-listed arguments, timeouts, and a kill switch that
  terminates the running process tree.
- **No secrets in the system.** Credentials are never written to memory,
  logs, reports, or agent messages. Finding one where it shouldn't be is
  reported to the boss without copying its value.
- **Domain guardrails** — finance is education/news only (no buy/sell
  signals, no orders); public content publishes only after boss approval;
  school work is mentor-only; mass account farming is banned; scan/pentest
  traffic goes through proxy/WARP so the home IP is never exposed.
- **Audit everything.** Append-only audit log; every approval, execution,
  delegation, and discussion lands in it.

## Discussions

Two kinds, both welcome:

- **Inside the company:** division heads discuss via the internal
  discussion mode above (2–6 participants, moderator-synthesised
  conclusions that become tasks).
- **Around the project:** use
  [GitHub Discussions](https://github.com/SofyanEkaFebriyanto/noir-company/discussions)
  for questions, show-and-tell, and architecture talk — and
  [Issues](https://github.com/SofyanEkaFebriyanto/noir-company/issues)
  for bugs and concrete proposals. (If Discussions isn't enabled yet,
  turn it on under repo Settings → Features.)

## Roadmap

v1.0.0 is the first tagged release: Phases 0–3 complete and live. Where
it goes next:

- Wake the remaining 13 divisions one by one as their work arrives
  (roster today, specialists tomorrow)
- Deeper goals tracking tying division work to boss-level objectives
- Discussion mode refinements from real usage (transcript quality, task
  extraction)

Roadmap items are intentions, not promises — the live system evolves with
its boss's actual work.

## Community

- 📖 Read first: [`POLICY.md`](POLICY.md) — the rules every agent (and
  contributor) operates under. UI changes also follow [`DESIGN.md`](DESIGN.md).
- 🤝 [`CONTRIBUTING.md`](CONTRIBUTING.md) — setup, tests, PR flow.
- 📜 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) — how we treat each other.
- 🔒 [`SECURITY.md`](SECURITY.md) — please report vulnerabilities
  privately, never in a public issue.
- 🗨️ Discussions above; ✨ stars and forks welcome — forks are how good
  ideas spread, even when the license is strict.

## Contributors

Built and maintained by **[Sofyan Eka Febriyanto](https://github.com/SofyanEkaFebriyanto)**
— founder, boss, and sole operator of the company.

Every PR merged here gets credited in [`CHANGELOG.md`](CHANGELOG.md) and on
the [contributors graph](https://github.com/SofyanEkaFebriyanto/noir-company/graphs/contributors).
Contributions are accepted under the terms in
[`CONTRIBUTING.md`](CONTRIBUTING.md).

## License

**All Rights Reserved.** Copyright © 2026 Sofyan Eka Febriyanto.

This repository is source-available for viewing, reference, and learning.
No permission is granted to use, copy, modify, distribute, sublicense, or
sell any part of this software without prior written permission from the
copyright holder. See [`LICENSE`](LICENSE) for the full text.

It is provided "as is", without warranty of any kind. The running company
holds tokens, keys, and personal data by design — if you fork it, run it
entirely with your own credentials and your own fence.

---

<div align="center">

**Noir Company v1.0.0** — 18 division heads · 154 tests · 0 external dependencies · 1 boss

Made by Sofyan Eka Febriyanto · [company.noirstudio.web.id](https://company.noirstudio.web.id)

</div>
