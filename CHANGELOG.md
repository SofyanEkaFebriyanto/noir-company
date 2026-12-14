# Changelog

All notable changes to Noir Company are documented here. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to semantic versioning from v1.0.0 onward.

## [Unreleased]

### Changed — Redesign dashboard: shell operator hitam-putih/biru

- Palet emas diganti hitam-putih dengan aksen utama biru; hijau untuk
  bangun/selesai, ungu untuk menunggu keputusan, merah untuk bahaya.
  Token berlapis primitif → semantik → komponen di `:root` `style.css`.
- Shell baru: sidebar navigasi dengan penanda bagian aktif, strip
  ringkasan (menunggu keputusan memimpin), urutan section mengikuti
  urgensi, task board sebagai antrean kerja utama.
- State diperkeras: skeleton mengikuti layout, fetch paralel per
  section dengan banner error + coba lagi (satu endpoint gagal tidak
  lagi mengosongkan halaman), tombol submit disabled selama request.
- Pencarian Ctrl/Cmd+K memfilter roster agent dan thread; peserta
  diskusi kini checkbox list; CSS ditulis mobile-first.
  Label status dan kontrak API tidak berubah.
- Task board: teks deskripsi/hasil panjang kini di-clamp dengan tombol
  Selengkapnya per blok (tidak lagi dinding teks), judul di-clamp
  2 baris, dan kolom Selesai dibatasi 5 terbaru + tombol tampilkan
  sisanya.

### Added — Diskusi Eksternal Antar-Muse via MCP Hub

- Scope token per divisi (`divisi:<division>`, hash di
  `auth.division_token_hashes`): satu akun Muse = satu divisi, loop
  sendiri via MCP. Token divisi hanya diterima di `/mcp`, tidak ada
  jalan ke approval/kill/topup.
- Tool MCP divisi: `discussion_wait` (long-poll maks 50 dtk; event
  `your_turn`/`task_assigned`/`review_requested`/`concluded`/
  `timeout`, satu waiter aktif per divisi), `discussion_speak`,
  `discussion_read`, `discussion_conclude`, `my_tasks`,
  `task_update`, `discussion_request_revision`, `report_to_boss`.
  Identitas aktor selalu dari token; giliran dan kepemilikan task
  ditegakkan server.
- Diskusi `external_mode`: peserta dipilih adaptif dari akun Muse
  terdaftar (bukan divisi aktif lane); lane internal tidak menjadi
  aktor dan tidak dibangunkan. Penyelesaian task memicu review
  moderator sebagai event MCP (maks 1x revisi, tertaut balik).
- Telegram: pesan biasa owner di `plain_discussion_chat_ids`
  membuka diskusi eksternal; laporan final moderator terposting
  ke grup. Setup sesi Muse: `docs/muse-bootstrap.md`.
  Spec: `docs/superpowers/specs/2026-12-13-noir-muse-mcp-discussion-design.md`.

### Added — Brief Perusahaan (diskusi adaptif otomatis)

- Bos cukup memberi satu brief: `POST /api/briefs`, MCP `brief_company`,
  atau form UI "Brief untuk perusahaan". Peserta dipilih adaptif dari
  divisi aktif v1 (skor kata kunci rute + irisan token profil), maks 4,
  moderator Product. Divisi tidak aktif tidak pernah dipilih.
- Diskusi berfase: ronde 1 proposal (+risiko), ronde berikutnya kritik
  usulan terlemah dengan perbaikan konkret. Kesimpulan diskusi brief
  **wajib** menjadi task (task_owner + task_title) yang memuat brief
  asli Bos; owner mengerjakan sampai selesai.
- Verifikasi moderator: task brief yang selesai memicu review Product
  terhadap brief asli — cukup berarti laporan final ke Bos, kurang
  berarti satu task revisi (tertaut balik ke diskusi), lalu final.
- Kolom baru `discussions.brief_mode` + `review_task_id` (migrasi DB
  lama otomatis). Diskusi macet tetap ditutup manual via UI/API.

### Added — Gateway Telegram (opsional, nonaktif bawaan)

- `core/telegram.py`: long-polling Bot API (stdlib) sebagai thread
  server. Hanya chat/user terdaftar yang dilayani; hanya perintah
  yang memicu kerja: `/brief` = brief perusahaan, `/task <divisi>`
  = task langsung, `/status`/`/help`. Pesan biasa diabaikan.
- Setiap giliran diskusi, kesimpulan, dan hasil task diposting balik
  ke grup atas nama kepala divisinya. Offset update + kaitan
  chat→diskusi persisten di `kv`, anti-replay & anti-double-post.
- Approval/kill switch sengaja tidak bisa dari Telegram (v1).
  Setup lengkap di `docs/telegram.md`; aktifkan via
  `telegram.enabled` + `NC_TELEGRAM_BOT_TOKEN` di `config.local.json`.

### Changed — Dashboard UI (design pass)

- Accessibility: skip-link, focus-visible menyeluruh, target sentuh
  minimum 44px, thread list bisa dibuka via keyboard (Enter/Space),
  budget bar jadi `progressbar` ARIA, `prefers-reduced-motion` dihormati,
  fokus Bos tidak hilang saat auto-refresh 15 detik, thread yang sedang
  dibaca tidak lagi ditarik ke bawah oleh refresh
- Visual: token radius bertingkat (kontrol/kartu/panel), kartu aktif v1
  tanpa border-left tebal (tint + dot status), login card radius panel +
  bayangan berlapis + brand mark, teks budget lebih ringkas, scrollbar
  pesan & teks terpilih bertema, safe-area di header/main
- Metadata: meta description, `theme-color`, favicon SVG, judul halaman
  lebih deskriptif, footer app dengan tautan repo
- Baru: `DESIGN.md` — dokumentasi sistem visual dashboard; `.github/FUNDING.yml`

## [1.0.0] — 2026-12-11

First tagged release. Everything shipped from the first commit through
the live Phase 3 system, gathered into one release.

### Added — Phase 0: Foundation

- Scaffold: `server.py` (HTTP API + static UI + scheduler + LLM queue),
  `config.json`, SQLite schema, project layout
- 18 division-head profiles under `agents/` (IDENTITY / SOUL / MEMORY),
  `tools/seed_agents.py`, and the company `POLICY.md`
- Append-only audit log
- Inter-agent message bus with maximum-turn caps
- Hard-stop budgets: per-agent and global daily caps, 07:00 WIB reset
- Priority LLM queue with backoff and a built-in mock lane
- Structured agent action parser (including DSML tolerance for DeepSeek)
- Autonomous heartbeat: bounded wake loop with anti-loop guards
- HTTP API with boss/manager token scopes and pre-auth rate limiting
- Dashboard UI: org chart, threads, audit view, kill switch

### Added — Phase 1: Work, Fenced

- Per-division LLM lanes with per-provider queues and fallback URLs
- Task board core: agents create and delegate tasks, anti-loop delegation
  rules, active task injected into agent context
- REST task-board API for boss and manager
- Tiered read tools (root allowlist, anti-SSRF) and tiered write tools
  (per-division tiers, folder locks)
- Locked 4-kind approval queue (money, external send, delete, customer
  data) — decisions reserved to the boss
- Morning digest at 07:05 WIB delivered to the boss thread

### Added — Phase 2: Technical Execution

- Sandbox runner: clean environment, hard resource limits
- `run_command` tool with command allowlist and argv validation
- Out-of-allowlist commands execute once, only via boss approval bound
  to the exact argv fingerprint
- Registered project folders (`project_roots`) for agent read/write/execute
- Kill switch terminates in-flight executions

### Added — Phase 3: Manager Interface

- MCP endpoint (JSON-RPC 2.0 over HTTP) with token-scoped tools:
  `company_status`, `list_agents`, `agent_profile`, `brief_agent`,
  `read_thread`, `list_tasks`, `task_report`, `list_approvals`,
  `start_discussion`, `list_discussions`, `discussion_report`
- `decide_approval` registered for the boss token only — managers cannot
  approve, top up budgets, or wake agents
- Company goals entering bounded agent context, with a goals panel in the UI
- REST parity for every MCP tool

### Added — Internal Discussions

- Discussion mode: 2–6 division heads plus a moderator, 1–3 turn-taking
  rounds, moderator closes with a conclusion convertible directly into a
  task
- Entry points: web UI, REST `/api/discussions`, MCP `start_discussion`,
  and the agent `start_discussion` action

### Added — Community & Project Health (v1.0.0)

- Rewritten English-primary `README.md` (features, architecture, safety
  model, API/MCP reference, roadmap)
- `LICENSE` (All Rights Reserved), `CODE_OF_CONDUCT.md`,
  `CONTRIBUTING.md`, `SECURITY.md`, this `CHANGELOG.md`
- GitHub issue templates, PR template, and a CI workflow running the
  full test suite

### Fixed / Hardened (across phases)

- SQLite locking, atomic folder locks, queue accounting, body-size caps
- Worker-lane rebinding, lane errors mid-task auto-continue, agents must
  close the active task before sleeping
- Hardening passes per phase: argv approval binding, write-flag handling,
  output caps, deny-listed arguments, project-folder locks, MCP argument
  type coercion, boss-goal priority, guard-before-body on sensitive routes
- `fetch_url` returns readable text instead of raw HTML; full task
  descriptions now enter agent context intact

### Verification

- 154 automated tests passing (`python3 -m unittest discover -s tests`)
- Live at https://company.noirstudio.web.id since 2026-12-09 —
  see `docs/deploy.md` for the production verification record

[Unreleased]: https://github.com/SofyanEkaFebriyanto/noir-company/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/SofyanEkaFebriyanto/noir-company/releases/tag/v1.0.0
