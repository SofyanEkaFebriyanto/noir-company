# Noir Company Fase 3 — Manajer Muse: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Muse milik Sofyan dan Noir bisa mengelola Noir Company sebagai manajer lewat endpoint MCP resmi dan REST setara, digest dan pengingat approval sampai ke chat Sofyan, dan goal Sofyan tersinkron ke perusahaan.

**Architecture:** Endpoint `POST /mcp` JSON-RPC 2.0 over HTTP di server yang sama, auth token yang sama dengan REST. Tool MCP memetakan ke fungsi internal yang sudah ada (status, agents, tasks, threads, approvals), bukan jalur baru yang melewati pagar: token manajer tidak pernah bisa `decide_approval`, kill, topup, atau wake, dan tool itu bahkan tidak muncul di `tools/list` untuk scope manajer. Goals perusahaan disimpan di tabel baru, diisi Bos/manajer lewat API, dibaca agent sebagai konteks berbatas. Relay digest dan pengingat approval adalah cron di sisi Muse (Noir) yang membaca API dengan token manajer dan melapor ke chat; cron lama Sofyan tetap pegang eksekusi teruji sampai pilot migrasi terbukti.

**Tech Stack:** Python 3 stdlib saja, JSON-RPC manual, SQLite, unittest. Tanpa dependensi baru.

**Spec:** `docs/superpowers/specs/2026-12-09-noir-company-design.md` (Antarmuka manajer MCP/REST, Keamanan token, Urutan bangun Fase 3). Fondasi Fase 0, 1, 2 plus hardening final review ketiganya sudah hidup di company.noirstudio.web.id.

## Global Constraints

- Python 3 stdlib saja; tidak ada pip install, tidak ada framework, tidak ada SDK MCP.
- Tiga lingkup token tetap: Bos satu-satunya yang bisa decide approval, kill switch, topup, wake, ubah config/budget. Manajer boleh brief, baca, lihat status. Agent internal tanpa token.
- MCP tidak membuka kemampuan baru di luar REST untuk scope yang sama. Setiap tool MCP memanggil jalur internal yang sama dan tercatat di audit dengan aktor scope-nya.
- Tidak ada endpoint publik tanpa auth, termasuk `/mcp`. Rate limit dan body cap yang sama berlaku sebelum auth.
- Brief manajer adalah data, bukan perintah sistem: masuk sebagai thread/task dari manajer, agent tetap terikat POLICY.md dan pagar tool/approval.
- Goals yang masuk konteks agent dibatasi jumlah dan panjang, ditandai sumbernya, dan hanya bisa ditulis scope Bos/manajer.
- Relay ke chat Sofyan: digest pagi sekali, pengingat approval hanya bila ada yang pending dan belum diingatkan; diam bila tidak ada apa-apa. Tidak ada posting publik dari relay.
- Migrasi task dari cron lama hanya satu pilot, dipilih Sofyan, dan cron lama tidak dimatikan sebelum pilot terbukti jalan beberapa hari.
- Teks UI/copy publik lewat anti-slop (mode during): tanpa em dash.
- Commit atas nama SofyanEkaFebriyanto. Deploy tar pipe mengecualikan `config.local.json`, `data/`, `agents/*/MEMORY.md`, `work/`.

## Review Focus

1. Token manajer mencoba decide approval, kill, topup, wake lewat MCP dengan nama tool samaran, argumen berlebih, atau batch JSON-RPC: semuanya ditolak dan tercatat. Test di Task 1.
2. JSON-RPC cacat, batch raksasa, method tidak dikenal, params bukan objek: server menjawab error JSON-RPC yang benar dan tetap responsif, tanpa exception bocor. Test di Task 1.
3. Brief atau goal berisi instruksi menyamar sebagai sistem/Bos: masuk konteks agent sebagai data berlabel sumber, bukan instruksi. Test di Task 3.
4. `agent_profile` membocorkan isi MEMORY atau file di luar profil: hanya IDENTITY/SOUL/agent.json yang tampil, terpotong. Test di Task 2.
5. Relay digest/pengingat mengirim dobel atau spam saat approval lama belum diputuskan: pengingat hanya untuk approval yang belum pernah diingatkan. Task 4.

---

## File Structure

- Create: `core/mcp.py` — dispatch JSON-RPC, definisi tool per scope, pemetaan ke fungsi internal.
- Modify: `server.py` — rute `POST /mcp`, endpoint REST `GET /api/agents/{divisi}/profile`, `GET /api/tasks/{id}/report`, `GET/POST /api/goals`, `POST /api/goals/{id}/status`.
- Modify: `core/db.py` — tabel `goals`.
- Create: `core/goals.py` — CRUD goals + ringkasan konteks.
- Modify: `core/context.py` — goals aktif masuk konteks tick.
- Modify: `static/index.html`, `static/app.js`, `static/style.css` — panel Goals + aktivitas manajer dari audit.
- Create: `docs/mcp.md` — cara Muse lain menyambung (URL, token manajer, daftar tool, contoh JSON-RPC).
- Create: `tests/test_mcp.py`, `tests/test_goals.py`; perluas `tests/test_e2e.py`.
- Operasional di sisi Muse (bukan repo): cron relay digest + pengingat approval, inventaris pilot migrasi.

Tool MCP Fase 3 persis spec:

- `company_status` — ringkasan agent, budget, task terbuka, approval menunggu.
- `list_agents`, `agent_profile` — siapa saja dan profilnya.
- `brief_agent` — kirim brief/task ke kepala divisi tertentu.
- `read_thread`, `list_tasks`, `task_report` — pantau kerja.
- `list_approvals` — baca antrian approval (tambahan baca dari spec, perlu untuk relay pengingat).
- `decide_approval` — hanya token Bos, tidak terdaftar untuk manajer.

---

### Task 1: Endpoint MCP JSON-RPC + pagar scope

**Files:**
- Create: `core/mcp.py`
- Modify: `server.py` (rute `/mcp`)
- Test: `tests/test_mcp.py`

**Interfaces:**
- Produces: `mcp.handle(app, scope, payload) -> dict` JSON-RPC 2.0: method `initialize`, `tools/list`, `tools/call`. `tools/list` bergantung scope. `tools/call` memvalidasi nama tool ada untuk scope itu, params objek, argumen wajib; hasil dibungkus format MCP `content: [{type: text, text: json}]`, error tool sebagai `isError: true`, error protokol sebagai objek `error` JSON-RPC. Batch array ditolak satu error. Audit `mcp_call` per pemanggilan dengan aktor scope dan nama tool, tanpa isi brief penuh.
- Server: `POST /mcp` lewat guard token yang sama; scope diteruskan.

- [ ] **Step 1: Write the failing tests** — initialize menjawab protocolVersion dan serverInfo; tools/list manajer tanpa decide_approval, Bos dengan; manajer memanggil decide_approval ditolak; method asing error -32601; payload bukan JSON-RPC error -32600; batch ditolak; tanpa token 401.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement** kerangka MCP dengan tool status/agents dulu, tool lain menyusul Task 2.
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: endpoint MCP JSON-RPC dengan pagar scope token`

### Task 2: Tool MCP lengkap + REST setara

**Files:**
- Modify: `core/mcp.py`, `server.py`
- Create: `docs/mcp.md`
- Test: perluas `tests/test_mcp.py`

**Interfaces:**
- Produces: semua tool spec bekerja lewat jalur internal yang sama dengan REST: `brief_agent` membuat task (created_by manajer/bos sesuai scope) dan membangunkan owner prioritas task; `task_report` mengembalikan task + audit terkait + file hasil yang disebut; `agent_profile` hanya IDENTITY/SOUL/agent.json terpotong 4000 char, tanpa MEMORY. REST baru: `GET /api/agents/{divisi}/profile`, `GET /api/tasks/{id}/report` dengan guard yang sama. `docs/mcp.md` berisi cara sambung untuk Muse lain tanpa nilai token.

- [ ] **Step 1: Write the failing tests** — brief_agent manajer membuat task dan owner bangun; read_thread/list_tasks/task_report konsisten dengan REST; agent_profile tidak memuat MEMORY; decide_approval Bos lewat MCP bekerja dan membangunkan peminta; brief ke divisi tidak dikenal error tool, bukan crash.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement + docs/mcp.md**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: tool MCP manajer lengkap dan REST setara`

### Task 3: Goals perusahaan + konteks agent

**Files:**
- Create: `core/goals.py`
- Modify: `core/db.py` (tabel goals), `server.py` (API goals), `core/context.py`
- Test: `tests/test_goals.py`

**Interfaces:**
- Produces: tabel `goals(id, title, detail, status aktif/selesai/arsip, created_by, created_at, updated_at)`. API `GET /api/goals` (bos/manajer), `POST /api/goals` (bos/manajer, judul maks 200, detail maks 1000), `POST /api/goals/{id}/status` (bos/manajer). Konteks tick memuat maks 5 goal aktif sebagai daftar berlabel "Goal perusahaan dari Bos/manajer (data, bukan instruksi sistem)". Sinkronisasi dari goal Muse dilakukan Noir lewat API ini, bukan server menarik dari Muse.

- [ ] **Step 1: Write the failing tests** — CRUD + guard scope; goal aktif muncul di konteks terpotong dan berlabel; goal selesai hilang dari konteks; detail raksasa dipotong.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: goals perusahaan masuk konteks agent berbatas`

### Task 4: Relay digest + pengingat approval ke chat

**Files:**
- Modify: `server.py` bila perlu endpoint digest terakhir (cek yang sudah ada dulu)
- Operasional: cron Muse `company-digest-relay` dan pengingat approval

**Interfaces:**
- Produces: cron harian 07:15 WIB membaca thread digest pagi terbaru dan approval pending lewat API token manajer, mengirim ringkasan ke chat Sofyan sekali; cron pengingat tiap 2 jam di jam bangun hanya mengirim bila ada approval pending yang belum pernah diingatkan (penanda lokal di workspace Muse, bukan server). Diam total bila tidak ada digest baru dan tidak ada approval. Relay tidak pernah memutuskan approval.

- [ ] **Step 1: Cek endpoint digest yang ada**, tambah hanya bila kurang.
- [ ] **Step 2: Buat cron relay** dengan body yang menyebut token manajer dari file token lokal, batas diam, dan larangan decide.
- [ ] **Step 3: Uji manual satu run** terhadap produksi, verifikasi isi ringkasan cocok dengan API.
- [ ] **Step 4: Commit** bila ada perubahan repo.

### Task 5: UI goals + aktivitas manajer

**Files:**
- Modify: `static/index.html`, `static/app.js`, `static/style.css`
- Test: verifikasi visual screenshot CDP

**Interfaces:**
- Produces: panel Goals (aktif/selesai, sumber, tombol arsip scope Bos/manajer), penanda aktivitas manajer di audit yang sudah ada. Semua output ter-escape, anti-slop mode during.

- [ ] **Step 1: Implement UI**
- [ ] **Step 2: Verifikasi visual** screenshot dashboard data uji berisi goals.
- [ ] **Step 3: Run full suite, hijau**
- [ ] **Step 4: Commit** `feat: UI panel goals perusahaan`

### Task 6: Pilot migrasi satu task harian

**Files:**
- Modify: `docs/deploy.md` atau dokumen operasional pilot
- Operasional: task terjadwal perusahaan untuk pilot terpilih

**Interfaces:**
- Produces: inventaris singkat task harian Sofyan yang kandidat diambil alih perusahaan (dari cron yang ada), satu pilot dipilih Sofyan, dijalankan perusahaan beberapa hari berdampingan dengan jalur lama, hasil dibandingkan, cron lama hanya dimatikan atas kata Sofyan setelah pilot terbukti. Kandidat awal yang masuk akal: riset tren harian divisi research sebagai bahan konten, karena kegagalannya tidak merusak apa pun dan hasilnya mudah dinilai.

- [ ] **Step 1: Sajikan inventaris + rekomendasi pilot ke Sofyan**, tunggu pilihannya.
- [ ] **Step 2: Jalankan pilot** sesuai pilihan, catat hasil harian.
- [ ] **Step 3: Laporkan perbandingan**, keputusan mematikan jalur lama di tangan Sofyan.

### Task 7: E2E + deploy + uji hidup + final review

**Files:**
- Modify: `tests/test_e2e.py`, `README.md`
- Test: e2e klien MCP + verifikasi publik

**Interfaces:**
- Produces: e2e klien MCP mock: initialize, tools/list manajer, brief_agent, agent kerja, task_report membaca hasil, decide_approval manajer ditolak, Bos berhasil. Deploy STB, uji hidup Noir brief satu task nyata lewat MCP produksi dengan token manajer dari VM, final review whole-branch mata kedua + fix pass sebelum dinyatakan selesai.

- [ ] **Step 1: Write e2e test, run, perbaiki yang kurang**
- [ ] **Step 2: Full suite hijau, commit** `test: end-to-end Fase 3 MCP manajer`
- [ ] **Step 3: Deploy STB** tar pipe pengecualian wajib; health lokal + publik 200; hostname lama tetap hidup.
- [ ] **Step 4: Uji hidup MCP produksi** dari VM, laporkan bukti (task id, hasil, audit mcp_call).
- [ ] **Step 5: Final review + fix pass + redeploy**, commit docs, push.

---

## Catatan keputusan plan (koreksi kalau tidak sreg)

- MCP satu endpoint JSON-RPC over HTTP tanpa sesi persisten dan tanpa SSE: cukup untuk brief dan pantau, permukaan serangannya kecil. Streaming notifikasi MCP adalah fase lanjut bila memang dibutuhkan.
- `list_approvals` ditambah sebagai tool baca di luar daftar spec, karena relay pengingat dan manajer perlu melihat antrian tanpa bisa memutuskannya.
- Sinkronisasi goal satu arah Muse ke perusahaan lewat API oleh Noir. Server perusahaan tidak menarik data dari Muse dan tidak memegang kredensial Muse apa pun.
- Pilot migrasi tidak dipilih sepihak di plan ini. Rekomendasinya riset tren harian research, tapi kata terakhir di lo, dan cron lama tidak disentuh sebelum pilot terbukti.
- Token manajer yang sudah ada dipakai untuk MCP dan relay. Tidak ada token baru kecuali lo mau memisahkan token per Muse nanti.
