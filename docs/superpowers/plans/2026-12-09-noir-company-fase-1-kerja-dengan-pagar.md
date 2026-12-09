# Noir Company Fase 1 — Kerja dengan Pagar: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agent mulai kerja nyata dengan pagar: lane LLM per divisi (provider beda-beda), task board + delegasi antar kepala, tool tier baca/tulis, approval queue 4 kind terkunci, digest pagi ke Bos.

**Architecture:** Tetap satu proses Python stdlib + SQLite di STB. Antrian LLM berubah dari satu worker global menjadi satu worker per lane (kunci url+model), jadi 18 divisi dengan provider berbeda jalan paralel dan 429 satu provider tidak menyumbat divisi lain. Task dan approval adalah tabel baru; aksi terstruktur agent bertambah `create_task`, `update_task`, `tool`, `request_approval`. Tool file/fetch lewat registry `core/tools.py` dengan root allowlist, daftar tolak kredensial, dan audit sebelum eksekusi.

**Tech Stack:** Python 3 stdlib saja, SQLite (WAL, koneksi terserialisasi Fase 0), unittest. Tanpa dependensi baru.

**Spec:** `docs/superpowers/specs/2026-12-09-noir-company-design.md` (bagian Task dan kerja nyata, Tool dan eksekusi teknis, Approval, UI dashboard, Urutan bangun Fase 1). Fondasi Fase 0 + hardening final review sudah hidup di company.noirstudio.web.id (commit `2f41173`).

## Global Constraints

- Python 3 stdlib saja; tidak ada pip install, tidak ada framework.
- Semua akses SQLite lewat koneksi terserialisasi `core.db.LockedConnection` yang sudah ada; transaksi multi-langkah pakai `BEGIN IMMEDIATE` ... `commit()`/`rollback()`.
- Budget tidak berubah: 40 panggilan LLM/agent/hari (aktif) / 10 (ringan), 30 pesan/agent/hari, cap global 400, reset 07:00 WIB, reservasi sebelum panggilan + refund hanya kegagalan definitif.
- Token scope tidak berubah: Bos satu-satunya yang bisa `decide_approval`, kill switch, topup. Manajer baca + brief. Tanpa token 401, scope salah 403, rate limit pre-auth tetap.
- Daftar tolak tool, apa pun tier-nya: `*credentials*`, `*.env*`, `*secret*`, `*token*`, `~/.ssh/`, folder konektor/Secure Vault, `config.local.json` server sendiri.
- Empat kind approval terkunci persis: `uang`, `kirim_keluar`, `hapus`, `data_pelanggan`. Kedaluwarsa default 24 jam.
- Aksi agent tetap satu blok JSON tervalidasi per langkah, maks 8 langkah per bangun, output tidak valid = audit + tidur.
- Teks UI/copy publik lewat anti-slop (mode during): tanpa em dash, tanpa klaim karangan.
- Commit atas nama SofyanEkaFebriyanto; pesan commit Bahasa Indonesia gaya repo.
- Deploy ke STB dengan tar pipe yang mengecualikan `config.local.json`, `data/`, `agents/*/MEMORY.md` (lihat `docs/deploy.md`).

## Review Focus

1. Path traversal dan symlink keluar dari write root (mis. `../../config.local.json`, symlink di dalam folder kerja menunjuk keluar) harus ditolak sebelum file disentuh. Test di Task 5/6.
2. `fetch_url` ke alamat privat/loopback/tailnet (SSRF ke 9Router, Caddy, LAN rumah dari server STB) harus ditolak setelah resolusi DNS, bukan hanya cek string hostname. Test di Task 5.
3. Delegasi task melingkar dan berantai (A delegasi B, B delegasi balik A, rantai dalam) harus berhenti di kedalaman maks 3 dan larangan siklus leluhur, bukan membakar budget 18 divisi. Test di Task 3.
4. Approval yang kedaluwarsa, diputuskan dua kali, atau dicoba diputuskan token manajer: 403/409 yang benar, agent peminta dibangunkan tepat sekali, status akhir tidak berubah oleh keputusan kedua. Test di Task 7.
5. Satu lane provider 429 beruntun atau lambat tidak boleh menunda divisi lain, dan budget divisi yang lane-nya gagal tetap ter-refund benar sementara divisi lain terpotong normal. Test di Task 1.

---

## File Structure

- Modify: `core/llm.py` — `LLMQueue` jadi router per lane: `submit(priority, agent_id, messages, lane_cfg)`, worker per kunci lane.
- Modify: `core/db.py` — skema tabel `tasks`, `approvals` di `init_schema`.
- Create: `core/tasks.py` — CRUD task, delegasi, anti-loop, query board.
- Create: `core/tools.py` — registry tool baca/tulis/fetch, root allowlist, daftar tolak, lock folder.
- Create: `core/approvals.py` — buat/putuskan/kedaluwarsa approval 4 kind.
- Create: `core/digest.py` — susun digest pagi dari DB.
- Modify: `core/actions.py` — tipe aksi baru + validasi field.
- Modify: `core/context.py` — task aktif + approval pending milik agent masuk konteks; instruksi aksi baru.
- Modify: `core/heartbeat.py` — eksekusi aksi baru, lane per divisi, digest ticker, expiry approval di ticker.
- Modify: `server.py` — API tasks/approvals, lane di status view.
- Modify: `static/index.html`, `static/app.js`, `static/style.css` — tab Tasks + Approvals, model lane di kartu divisi.
- Modify: `config.json` — default `lanes: {}`, `tools` roots, `tasks` batas, `approvals.expiry_hours`, `digest.hour_wib`.
- Create: `tests/test_lanes.py`, `tests/test_tasks.py`, `tests/test_tools.py`, `tests/test_approvals.py`, `tests/test_digest.py`; perluas `tests/test_e2e.py`.

Konfigurasi lane per divisi hidup di `config.local.json` produksi (gitignored), bentuknya:

```json
{
  "lane": {"url": "http://localhost:20128/v1", "model": "agnes/agnes-3.0-flash", "api_key_env": "NC_LANE_KEY"},
  "lanes": {
    "marketing": {"url": "https://provider-a.example/v1", "model": "model-a", "api_key_env": "NC_LANE_MARKETING"},
    "finance":   {"url": "https://provider-b.example/v1", "model": "model-b", "api_key_env": "NC_LANE_FINANCE"}
  }
}
```

Divisi tanpa entri `lanes` memakai lane global. Kunci API per lane dari env var di `~/.config/noir-company/env` di STB, tidak pernah masuk repo/chat/log.

---

### Task 1: Lane per divisi + antrian per lane

**Files:**
- Modify: `core/llm.py` (`LLMQueue`), `core/heartbeat.py` (submit pakai lane divisi), `config.json` (`"lanes": {}`), `server.py` (model lane di `agents_view`)
- Test: `tests/test_lanes.py`

**Interfaces:**
- Consumes: `llm.call_lane(lane_cfg, messages)`, `audit.log`, pola future + prioritas Fase 0.
- Produces: `llm.lane_for(cfg, division) -> dict` (entri `cfg["lanes"][division]` atau `cfg["lane"]`); `LLMQueue(cfg, conn)` dengan `submit(priority, agent_id, messages, lane_cfg) -> Future`, `pending() -> int` (total semua lane), `start()`/`stop()` idempoten. Worker per kunci `(url, model)` dibuat malas saat submit pertama ke lane itu; prioritas Bos > approval > task > heartbeat berlaku di dalam satu lane. Future yang dibatalkan dilewati worker (perilaku hardening Fase 0 dipertahankan per lane).

- [ ] **Step 1: Write the failing tests**

```python
class TestLaneRouting(unittest.TestCase):
    def test_lane_for_falls_back_to_global(self):
        cfg = {"lane": {"url": "mock://", "model": "global"},
               "lanes": {"marketing": {"url": "mock://", "model": "mkt"}}}
        self.assertEqual(llm.lane_for(cfg, "marketing")["model"], "mkt")
        self.assertEqual(llm.lane_for(cfg, "finance")["model"], "global")

    def test_slow_lane_does_not_block_other_lane(self):
        # lane A mock lambat (mock_delay 1.0), lane B mock cepat;
        # submit A dulu, B harus selesai sebelum A.
        ...
        self.assertLess(b_done_at, a_done_at)

    def test_failing_lane_refunds_only_its_agent(self):
        # lane A mock gagal (mock_fail True), lane B sukses;
        # heartbeat marketing (lane A) refund, finance (lane B) terpotong.
        ...
```

Mock lane mendukung `mock_delay` (detik) dan `mock_fail` (bool) di `call_lane` cabang `mock://`, khusus test.

- [ ] **Step 2: Run tests, verify they fail** (`lane_for` belum ada, antrian masih global)
- [ ] **Step 3: Implement router per lane** di `core/llm.py`; heartbeat mengambil `lane_for(self.cfg, division)` tiap langkah; `agents_view` menambah field `lane_model`.
- [ ] **Step 4: Run full suite** — test lama yang membangun `LLMQueue(lane_cfg, conn)` diperbarui ke `LLMQueue(cfg, conn)` + `submit(..., lane_cfg)`; semua hijau.
- [ ] **Step 5: Commit** `feat: lane LLM per divisi dengan antrian per provider`

### Task 2: Skema + core tasks

**Files:**
- Modify: `core/db.py` (tabel `tasks`), `config.json` (`"tasks": {"max_depth": 3, "max_children": 5, "max_open_per_owner": 10}`)
- Create: `core/tasks.py`
- Test: `tests/test_tasks.py`

**Interfaces:**
- Produces: `tasks.create(conn, title, description, owner, created_by, parent_id=None, priority="normal", cfg=None) -> int` (raise `tasks.TaskRejected` dengan alasan Indonesia bila: owner tidak dikenal dicek pemanggil, depth > maks, anak induk > maks, task terbuka owner > maks, siklus leluhur); `tasks.get(conn, task_id) -> dict|None`; `tasks.list_tasks(conn, status=None, owner=None, limit=100) -> list[dict]`; `tasks.active_for(conn, owner) -> list[dict]` (status baru/jalan/menunggu_approval); `tasks.update(conn, task_id, actor, status=None, result=None) -> dict` (hanya owner atau bos/manajer sebagai actor; transisi sah: baru→jalan/menunggu_approval/selesai/gagal, jalan→menunggu_approval/selesai/gagal, menunggu_approval→jalan/gagal; selesai/gagal terminal); kolom `depth` dihitung dari induk, `created_at`/`updated_at` ISO UTC.
- Status persis: `baru`, `jalan`, `menunggu_approval`, `selesai`, `gagal`.

- [ ] **Step 1: Write the failing tests** — buat task, delegasi anak depth+1, tolak depth 4, tolak anak ke-6, tolak siklus (induk jadi keturunan dirinya lewat parent_id paksa), transisi ilegal ditolak, update oleh bukan owner ditolak, `active_for` hanya status aktif.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement** `core/tasks.py` + skema; semua mutasi dalam `BEGIN IMMEDIATE`.
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: task board core dengan anti-loop delegasi`

### Task 3: Aksi task agent + konteks task aktif

**Files:**
- Modify: `core/actions.py` (tipe `create_task` field title/description/owner, `update_task` field task_id/status), `core/context.py` (bagian task aktif + instruksi aksi baru), `core/heartbeat.py` (eksekusi dua aksi, delegasi membangunkan owner prioritas task)
- Test: perluas `tests/test_tasks.py` + `tests/test_heartbeat.py`

**Interfaces:**
- Consumes: `tasks.create/update/active_for` dari Task 2; pola outcome string Fase 0.
- Produces: agent bisa membuat task untuk diri sendiri atau delegasi ke kepala lain (owner divisi lain wajib ada; parent_id opsional harus task milik pengirim); `update_task` hanya task miliknya, `result` wajib saat status selesai; konteks tick memuat daftar task aktif miliknya (id, judul, status, pembuat) dan aturan: brief belum selesai = task belum selesai, jangan tidur sebelum status diperbarui atau dilaporkan terhalang.

- [ ] **Step 1: Write the failing tests** — mock agent delegasi ke research: task tercipta depth benar, research terbangun (wake antre), konteks research memuat task itu; agent update task orang lain ditolak outcome; rantai delegasi A→B→A berhenti di batas depth/siklus (Review Focus 3).
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: agent buat dan delegasi task, task aktif masuk konteks`

### Task 4: API tasks

**Files:**
- Modify: `server.py`
- Test: perluas `tests/test_e2e.py` (kelas API)

**Interfaces:**
- Produces: `GET /api/tasks?status=&owner=` (bos/manajer), `GET /api/tasks/{id}` (bos/manajer), `POST /api/tasks` `{title, description, owner}` (bos/manajer; membangunkan owner prioritas Bos untuk token bos, prioritas task untuk manajer), `POST /api/tasks/{id}/update` `{status, result}` (bos saja untuk menutup paksa; manajer 403). Audit `create_task`/`update_task` dengan actor scope. Validasi owner divisi ada, judul tidak kosong, body cap Fase 0 berlaku.

- [ ] **Step 1: Write the failing tests** — manajer buat task 201 + owner terbangun, tanpa token 401, owner ngawur 400, manajer update 403, bos tutup task 200.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: API task board untuk Bos dan manajer`

### Task 5: Tool tier baca (file, list, search, fetch)

**Files:**
- Create: `core/tools.py`
- Modify: `config.json` (`"tools": {"read_roots": ["work", "agents"], "write_roots": ["work"], "fetch_enabled": true}`)
- Test: `tests/test_tools.py`

**Interfaces:**
- Produces: `tools.run_tool(cfg, agents_dir, division, name, args) -> str` (hasil teks untuk konteks agent; kegagalan = string `Gagal: ...`, bukan exception, kecuali bug); tool baca: `read_file {path}` cap 32 KB, `list_dir {path}` maks 200 entri, `search_text {query, path?}` maks 50 hasil, `fetch_url {url}` cap 64 KB timeout 10 dtk. Path relatif terhadap root perusahaan (folder kode); resolusi `os.path.realpath` wajib di dalam salah satu read root. Daftar tolak pola nama file + `config.local.json` + `.ssh` di mana pun. `fetch_url`: hanya http/https, hostname diresolusi, semua IP hasil resolusi wajib publik (`ipaddress.ip_address(...).is_global`), redirect diikuti maks 3 dengan cek ulang tiap hop, Content-Type teks saja.
- Audit dilakukan pemanggil (heartbeat) sebelum eksekusi; `run_tool` sendiri tidak menulis DB.

- [ ] **Step 1: Write the failing tests** — baca file di root ok; `../config.local.json` ditolak; symlink keluar root ditolak; file `rahasia-token.txt` di dalam root ditolak pola; fetch ke `http://127.0.0.1:20128/` ditolak; fetch hostname yang diresolusi ke IP privat ditolak (monkeypatch `socket.getaddrinfo`); fetch publik ok (server HTTP lokal di 127.0.0.1 TIDAK dipakai untuk kasus ok karena justru harus ditolak: pakai monkeypatch urlopen).
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: tool tier baca dengan root allowlist dan anti-SSRF`

### Task 6: Tool tier tulis + lock folder + aksi tool di heartbeat

**Files:**
- Modify: `core/tools.py` (`write_file`, `append_file`), `core/actions.py` (tipe `tool` field name/args), `core/heartbeat.py` (eksekusi aksi tool + audit sebelum jalan), `core/context.py` (daftar tool + tier di instruksi)
- Test: perluas `tests/test_tools.py` + `tests/test_heartbeat.py`

**Interfaces:**
- Produces: `write_file {path, content}` dan `append_file {path, content}` hanya di dalam `write_roots` (default `work/`; subfolder per divisi dibuat otomatis `work/<divisi>/` dan agent hanya boleh menulis di subfolder divisinya sendiri kecuali root bersama `work/shared/`), cap content 64 KB, daftar tolak sama, direktori induk dibuat. Lock per folder: tabel kv kunci `write_lock:<realpath folder>` berisi divisi + kedaluwarsa 10 menit; agent lain yang menulis folder sama saat lock aktif ditolak outcome; lock diperbarui tiap tulis pemiliknya. Aksi `tool` di heartbeat: audit `tool_call` {name, args terpotong} sebelum eksekusi, outcome hasil tool (terpotong 4000 char) masuk langkah berikutnya. Tool tidak dikenal / tier eksekusi / tier keluar = outcome ditolak yang menyuruh `request_approval` bila menyentuh 4 kind.

- [ ] **Step 1: Write the failing tests** — tulis di `work/marketing/catatan.md` ok; tulis di `work/finance/` oleh marketing ditolak; tulis keluar root ditolak; lock folder bersama: marketing pegang `work/shared`, finance ditolak sampai kedaluwarsa; audit tool_call tercatat sebelum hasil; mock agent pakai read_file lalu report isi file (loop dua langkah).
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: tool tier tulis per divisi dengan lock folder`

### Task 7: Approval queue 4 kind

**Files:**
- Modify: `core/db.py` (tabel `approvals`), `config.json` (`"approvals": {"expiry_hours": 24}`)
- Create: `core/approvals.py`
- Modify: `core/actions.py` (tipe `request_approval` field kind/title/detail), `core/heartbeat.py` (eksekusi + expiry di ticker + bangunkan peminta saat diputuskan), `core/context.py` (approval pending milik agent + aturan 4 kind), `server.py` (API)
- Test: `tests/test_approvals.py`

**Interfaces:**
- Produces: `approvals.create(conn, kind, title, detail, recommendation, agent, task_id=None, expiry_hours=24) -> int` (kind di luar 4 terkunci ditolak); `approvals.list_pending(conn) -> list[dict]`; `approvals.decide(conn, approval_id, decision, decided_by, note="") -> dict` (hanya status pending; sudah diputuskan/kedaluwarsa raise `approvals.ApprovalClosed`); `approvals.expire_due(conn) -> list[dict]` (pending lewat expires_at jadi expired). API: `GET /api/approvals` (bos/manajer), `POST /api/approvals/{id}/decide` `{decision: "approved"|"rejected", note}` (bos saja; manajer 403; sudah tertutup 409). Keputusan dan kedaluwarsa mengirim pesan system ke inbox agent peminta + wake prioritas approval, tepat sekali. Task terkait berstatus menunggu_approval kembali ke jalan saat approved, gagal saat rejected/expired dengan result berisi keputusan.

- [ ] **Step 1: Write the failing tests** — kind ngawur ditolak; manajer decide 403; bos approve membangunkan agent sekali dan task lanjut; decide kedua 409; expiry 24 jam lewat ticker mengubah status + bangunkan agent; agent request_approval dari mock loop tercatat pending.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: approval queue 4 kind terkunci, keputusan hanya Bos`

### Task 8: Digest pagi

**Files:**
- Create: `core/digest.py`
- Modify: `core/heartbeat.py` (ticker cek digest), `config.json` (`"digest": {"hour_wib": 7, "minute_wib": 5}`)
- Test: `tests/test_digest.py`

**Interfaces:**
- Produces: `digest.build(conn, cfg, now=None) -> str` ringkasan Markdown ringkas: task selesai 24 jam terakhir (judul + owner), task terbuka per divisi, approval pending (judul + kind + umur), pemakaian budget kemarin per divisi aktif, error lane 24 jam. `digest.maybe_send(scheduler, now=None) -> bool`: sekali per hari budget setelah 07:05 WIB (kv `last_digest_day`), kirim sebagai pesan kind `report` dari `system` ke thread laporan Bos, audit `digest_sent`. Ticker heartbeat memanggilnya tiap menit.

- [ ] **Step 1: Write the failing tests** — build memuat task selesai dan approval pending dari data uji; maybe_send sebelum 07:05 tidak kirim, sesudah kirim sekali, panggilan kedua hari sama tidak kirim lagi.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: digest pagi 07:05 WIB ke thread Bos`

### Task 9: UI Tasks + Approvals + lane di kartu

**Files:**
- Modify: `static/index.html`, `static/app.js`, `static/style.css`
- Test: verifikasi visual screenshot CDP (pola Fase 0: chrome-headless-shell + websockets, server lokal data uji)

**Interfaces:**
- Consumes: API Task 4/7, `lane_model` dari Task 1.
- Produces: tab/panel Task board kolom per status (baru, jalan, menunggu approval, selesai, gagal) dengan judul, owner, pembuat, umur; panel Approval pending dengan kind, detail, rekomendasi agent, tombol Setuju/Tolak (hanya tampil berguna untuk token Bos; token manajer melihat daftar tanpa tombol aktif); kartu divisi menampilkan model lane. Semua output agent di-escape (pola `esc()` Fase 0). Anti-slop mode during, arah visual sama: gelap hangat aksen emas.

- [ ] **Step 1: Implement UI** mengikuti pola render Fase 0 (poll status diperluas ke tasks/approvals).
- [ ] **Step 2: Verifikasi visual** screenshot login + dashboard dengan data uji task/approval; cek tidak ada overflow, tombol approval terlihat, kartu lane tampil.
- [ ] **Step 3: Run full suite, hijau**
- [ ] **Step 4: Commit** `feat: UI task board, approval queue, lane per divisi`

### Task 10: E2E Fase 1 + deploy + uji hidup

**Files:**
- Modify: `tests/test_e2e.py` (alur Fase 1), `README.md` (status Fase 1), `docs/deploy.md` (config lanes + env per lane + folder work/)
- Test: e2e mock + verifikasi publik

**Interfaces:**
- Produces: e2e satu alur: Bos buat task marketing → Nadia delegasi subtask research → Sinta pakai tool read_file → Sinta update_task selesai → Nadia request_approval kind kirim_keluar → manajer decide 403 → Bos approve → Nadia terbangun dan report. Semua audit tercatat, budget terpotong sesuai jumlah panggilan.

- [ ] **Step 1: Write e2e test, run, perbaiki yang kurang**
- [ ] **Step 2: Full suite hijau, commit** `test: end-to-end Fase 1 task, tool, approval`
- [ ] **Step 3: Deploy STB** tar pipe dengan pengecualian wajib; folder `work/` dibuat di STB; restart service; health lokal + publik 200, lane live.
- [ ] **Step 4: Uji hidup pertama Fase 1**: satu task nyata kecil ke divisi aktif lewat API publik, pantau thread/task/audit sampai selesai atau terhalang approval; laporkan bukti ke Sofyan (task id, status akhir, budget terpakai). Config lane per divisi diisi bertahap sesuai provider yang Sofyan sediakan; sampai itu semua divisi tetap lane global dan itu dicatat apa adanya.
- [ ] **Step 5: Commit docs + push** `docs: Fase 1 hidup, panduan lane per divisi`

---

## Catatan keputusan plan (koreksi kalau tidak sreg)

- Lane per divisi di `config.local.json`, bukan `agent.json`: provider dan kunci adalah config produksi, bukan identitas agent; repo tetap bersih dari rahasia.
- Antrian per lane, bukan concurrency global dinaikkan: provider beda memang tidak berbagi rate limit, dan satu provider lambat tidak boleh menyumbat divisi lain. Prioritas tetap berlaku di dalam lane yang sama.
- `fetch_url` masuk tier baca sesuai spec, tapi dengan anti-SSRF ketat karena server di STB rumah: IP hasil resolusi wajib publik. Tanpa itu agent bisa membaca layanan LAN/tailnet Sofyan.
- Tulis file dibatasi subfolder divisi sendiri + `work/shared/` ber-lock. Folder proyek di luar perusahaan (repo Sofyan lain) belum dibuka di Fase 1; itu keputusan Bos terpisah saat Fase 2 eksekusi.
- Digest dikirim server ke thread Bos; relay ke chat oleh Noir (cron cek API) adalah langkah operasional di luar kode server, menyusul setelah digest terbukti jalan.
