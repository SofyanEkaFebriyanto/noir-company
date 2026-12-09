# Noir Company Fase 0 (Fondasi Hidup) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 18 kepala divisi hidup sebagai agent nyata: profil folder, bus pesan antar agent, heartbeat otonom dengan loop terbatas, antrian LLM berbudget hard-stop, audit log, dan UI dashboard baca di company.noirstudio.web.id. Agent bisa ngobrol dan lapor; belum ada tool eksekusi (Fase 1-2).

**Architecture:** Satu proses Python 3 stdlib-first (`server.py`) berisi HTTP API + UI statis + scheduler heartbeat (thread) + antrian LLM global (thread worker, concurrency 1). State awet di SQLite (`data/noir-company.db`) dan folder profil `agents/<divisi>/`. Semua panggilan LLM lewat antrian prioritas ke 9Router (OpenAI-compatible); lane mock untuk test. Setiap aksi agent ditulis ke audit log sebelum dijalankan.

**Tech Stack:** Python 3.11+ stdlib saja (http.server, sqlite3, threading, urllib, json, unittest). Tanpa dependensi pip. UI HTML/CSS/JS vanilla.

**Spec:** `docs/superpowers/specs/2026-12-09-noir-company-design.md` (disetujui Sofyan 2026-12-09). Plan ini mengimplementasikan Fase 0 saja. Fase 1 (task + tool baca/tulis + approval), Fase 2 (eksekusi teknis), Fase 3 (MCP manajer) masing-masing plan terpisah setelah fondasi terbukti, supaya interface-nya nyata bukan tebakan.

## Global Constraints

- Murni pemakaian pribadi Sofyan. Bukan SaaS, bukan multi-tenant, tidak dijual.
- ToS-safe: tidak ada automasi sesi akun Muse, tidak ada pooling akun, tidak ada kredensial Muse disimpan. Otak agent = lane LLM 9Router milik Sofyan. Muse lain masuk hanya sebagai manajer via API/MCP resmi (Fase 3).
- Agent nyata = 18 kepala divisi. V1 aktif dalam: marketing, finance, engineering, research, product. 13 divisi lain seed ringan.
- Budget default: 40 panggilan LLM/agent/hari, 30 pesan terkirim/agent/hari, cap global 400 panggilan LLM/hari, reset 07:00 WIB. Maks 12 giliran per thread, maks 8 langkah per bangun.
- Heartbeat rutin default 2 jam per agent (digeser antar agent), jam tenang 6 jam (malam/weekend mengikuti ritme kantor).
- Approval 4 kind terkunci (UANG, KIRIM KELUAR, HAPUS, DATA PELANGGAN) berlaku sejak desain; implementasi approval queue di Fase 1. Di Fase 0 agent tidak punya tool keluar sama sekali.
- Token: Bos (UI Sofyan, satu-satunya yang bisa kill switch/config), manajer (Muse Sofyan + Noir, brief + baca, tidak bisa approve/kill). Tidak ada endpoint tanpa auth.
- Port default 8096, akses publik company.noirstudio.web.id lewat tunnel Cloudflare, token wajib, rate limit di server.
- Guardrail POLICY.md diinjeksi ke konteks tiap agent: mentor-only PKL/sekolah, publish gate, motion-video berhenti total, finance tanpa sinyal beli/jual, mass-farming dilarang, scan wajib proxy/WARP, kredensial tidak pernah masuk konteks/log/pesan.
- Daftar tolak file yang tidak pernah bisa dibaca agent: `*credentials*`, `*.env*`, `*secret*`, `*token*`, `~/.ssh/`, folder konektor/Secure Vault, config server sendiri. (Tool file baru ada Fase 1; daftar ini dikunci di config sejak Fase 0.)
- Commit atas nama SofyanEkaFebriyanto. Bahasa UI dan laporan: Indonesia.

## Review Focus

Lima mode gagal yang paling mungkin menggigit dan harus dipin test di task pemiliknya:

1. **VM reboot di tengah loop agent** — state DB harus konsisten, pesan tidak terkirim dobel, agent lanjut dari inbox. (Task 8, 11)
2. **Lane 429 beruntun** — panggilan gagal tidak memotong budget, retry maks 3x per langkah lalu agent tidur, antrian tidak macet permanen. (Task 6, 8)
3. **Batas hari budget 07:00 WIB dan jam tenang lintas tengah malam** — agent tidak dapat jatah dobel atau kehilangan jatah karena timezone. (Task 5, 8)
4. **Dua agent membalas thread yang sama bersamaan** — maks giliran tetap ditegakkan, tidak ada pesan ke-13 lolos karena race. (Task 4)
5. **Token manajer mencoba aksi Bos** (kill switch, wake paksa, ubah budget) — harus 403; tanpa token 401; rate limit menahan brute force token. (Task 9)

---

## File Structure

```
noir-company/
  server.py                 # entry: HTTP API + UI statis + start scheduler/queue
  config.json               # lane, budget, heartbeat, port, token hash, deny-list
  POLICY.md                 # guardrail perusahaan
  core/
    __init__.py
    db.py                   # koneksi SQLite + skema + migrasi versi
    profiles.py             # baca/validasi folder profil agent
    audit.py                # audit log append-only
    bus.py                  # thread + pesan + inbox + maks giliran
    budget.py               # jatah harian per agent + cap global + reset 07:00
    llm.py                  # antrian prioritas + klien lane 9Router + mock
    actions.py              # parser/validator aksi terstruktur agent
    context.py              # rakit konteks tick agent (profil+policy+inbox+budget)
    heartbeat.py            # scheduler + loop terbatas per bangun + anti-loop
    auth.py                 # token scope bos/manajer + rate limit
  agents/
    <18 divisi>/IDENTITY.md SOUL.md MEMORY.md agent.json skills/
  static/
    index.html  app.js  style.css
  tests/
    test_db.py test_profiles.py test_audit.py test_bus.py test_budget.py
    test_llm.py test_actions.py test_heartbeat.py test_api.py test_e2e.py
  data/                     # noir-company.db (gitignored)
  tools/
    seed_agents.py          # generate folder profil 18 divisi
```

Tanggung jawab per file satu. `core/*` tidak mengimpor `server.py`. Semua modul core menerima koneksi DB atau config sebagai argumen (bisa ditest tanpa server).

Skema SQLite Fase 0 (dikunci di Task 1):

```sql
agents(id TEXT PRIMARY KEY, division TEXT UNIQUE, name TEXT,
       status TEXT DEFAULT 'sleeping',  -- sleeping|awake|killed|budget_out
       created_at TEXT)
threads(id INTEGER PRIMARY KEY, title TEXT, created_by TEXT,
        status TEXT DEFAULT 'open',     -- open|closed
        turn_count INTEGER DEFAULT 0, created_at TEXT, closed_at TEXT)
thread_participants(thread_id INTEGER, agent_id TEXT,
                    PRIMARY KEY(thread_id, agent_id))
messages(id INTEGER PRIMARY KEY, thread_id INTEGER, sender TEXT,
         recipient TEXT, kind TEXT,     -- chat|report|system
         body TEXT, created_at TEXT, read_at TEXT)
budget(agent_id TEXT, day TEXT, llm_calls INTEGER DEFAULT 0,
       messages_sent INTEGER DEFAULT 0, top_up INTEGER DEFAULT 0,
       PRIMARY KEY(agent_id, day))
audit(id INTEGER PRIMARY KEY, ts TEXT, actor TEXT, action TEXT,
      detail TEXT)                      -- detail JSON
kv(key TEXT PRIMARY KEY, value TEXT)
```

`sender`/`recipient`/`created_by`/`actor` berisi id agent, `bos`, `manajer`, atau `system`.

---

### Task 1: Scaffold proyek, config, skema DB

**Files:**
- Create: `core/__init__.py`, `core/db.py`, `config.json`, `.gitignore`, `tests/test_db.py`
- Create: `README.md`

**Interfaces:**
- Produces: `db.connect(path: str) -> sqlite3.Connection` (row factory dict-like, WAL, foreign_keys on); `db.init_schema(conn) -> int` (versi skema); `db.load_config(path: str) -> dict` dengan default terisi untuk kunci yang hilang.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_db.py
import unittest, tempfile, os
from core import db

class TestDb(unittest.TestCase):
    def test_schema_created_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db"))
            v1 = db.init_schema(conn)
            v2 = db.init_schema(conn)  # jalan dua kali tidak error
            self.assertEqual(v1, v2)
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"agents","threads","thread_participants",
                "messages","budget","audit","kv"} <= tables)

    def test_config_defaults(self):
        cfg = db.load_config("/nonexistent/config.json")
        self.assertEqual(cfg["port"], 8096)
        self.assertEqual(cfg["budget"]["llm_calls_per_agent_day"], 40)
        self.assertEqual(cfg["budget"]["global_llm_calls_day"], 400)
        self.assertEqual(cfg["heartbeat"]["routine_hours"], 2)
```

- [ ] **Step 2: Jalankan, pastikan gagal**

Run: `python3 -m unittest tests.test_db -v`
Expected: FAIL `ModuleNotFoundError: No module named 'core'`

- [ ] **Step 3: Implementasi `core/db.py`**

`DEFAULT_CONFIG` berisi: `port 8096`, `lane {url, model, api_key_env, fallback_urls}`, `budget {llm_calls_per_agent_day 40, messages_per_agent_day 30, global_llm_calls_day 400, reset_hour_wib 7}`, `heartbeat {routine_hours 2, quiet_hours 6, max_steps_per_wake 8, max_thread_turns 12}`, `auth {bos_token_hash, manager_token_hash, rate_limit_per_minute 120}`, `deny_paths` (daftar tolak Global Constraints), `agents_dir "agents"`, `db_path "data/noir-company.db"`. `load_config` merge dangkal per seksi di atas default. Skema persis seperti di File Structure, versi skema disimpan di `kv.schema_version`.

- [ ] **Step 4: Jalankan test, pastikan lulus**

Run: `python3 -m unittest tests.test_db -v`
Expected: PASS (2 tests)

- [ ] **Step 5: `.gitignore` + README + commit**

`.gitignore`: `data/`, `__pycache__/`, `*.pyc`, `config.local.json`. README: apa ini, cara jalan (`python3 server.py`), tautan spec dan plan.

```bash
git add -A && git commit -m "feat: scaffold Noir Company, config, skema DB Fase 0"
```

---

### Task 2: Profil agent — loader, validator, seed 18 divisi

**Files:**
- Create: `core/profiles.py`, `tools/seed_agents.py`, `tests/test_profiles.py`
- Create (generated, di-commit): `agents/<18 divisi>/...`, `POLICY.md`

**Interfaces:**
- Consumes: `db.load_config` (Task 1).
- Produces: `profiles.Profile` dataclass `(division, name, identity, soul, memory, skills: dict[str,str], config: dict)`; `profiles.list_divisions(agents_dir) -> list[str]`; `profiles.load_profile(agents_dir, division) -> Profile`; `profiles.validate_profile(agents_dir, division) -> list[str]` (daftar error, kosong = valid); `profiles.DIVISIONS: list[str]` 18 divisi; `profiles.ACTIVE_V1: list[str]` 5 divisi aktif.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_profiles.py
import unittest, tempfile, os, json
from core import profiles

class TestProfiles(unittest.TestCase):
    def test_divisions_locked(self):
        self.assertEqual(len(profiles.DIVISIONS), 18)
        self.assertEqual(set(profiles.ACTIVE_V1),
            {"marketing","finance","engineering","research","product"})

    def test_load_and_validate(self):
        with tempfile.TemporaryDirectory() as d:
            div = os.path.join(d, "marketing"); os.makedirs(div)
            open(os.path.join(div,"IDENTITY.md"),"w").write("# Nadia\nKepala Marketing")
            open(os.path.join(div,"SOUL.md"),"w").write("Tegas soal fakta.")
            open(os.path.join(div,"MEMORY.md"),"w").write("")
            json.dump({"name":"Nadia","heartbeat_hours":2},
                      open(os.path.join(div,"agent.json"),"w"))
            p = profiles.load_profile(d, "marketing")
            self.assertEqual(p.name, "Nadia")
            self.assertIn("Kepala Marketing", p.identity)
            self.assertEqual(profiles.validate_profile(d, "marketing"), [])

    def test_validate_catches_missing(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "finance"))
            errs = profiles.validate_profile(d, "finance")
            self.assertTrue(any("IDENTITY" in e for e in errs))
```

- [ ] **Step 2: Jalankan, pastikan gagal**

Run: `python3 -m unittest tests.test_profiles -v`
Expected: FAIL import error

- [ ] **Step 3: Implementasi `core/profiles.py`**

`DIVISIONS` persis 18 dari spec. `agent.json` default: `name`, `heartbeat_hours` (2 aktif / 6 ringan), `budget_llm_calls` (40 aktif / 10 ringan), `active_v1` bool. Validator: IDENTITY/SOUL/MEMORY ada dan IDENTITY tidak kosong, agent.json valid JSON dan punya `name`.

- [ ] **Step 4: `tools/seed_agents.py` + POLICY.md, jalankan seed**

Seed menulis folder 18 divisi. Lima divisi aktif dapat IDENTITY/SOUL utuh (nama persona baru, jabatan, tanggung jawab sesuai task Sofyan: marketing = personal branding/konten, finance = briefing/watchlist edukasi, engineering = bantu proyek, research = intel provider/tren, product = kawal goal/prioritas) plus satu skill awal per divisi aktif. 13 divisi lain seed ringan (IDENTITY singkat, SOUL generik perusahaan). `POLICY.md` berisi guardrail Global Constraints verbatim dalam bahasa yang ditujukan ke agent. Seed tidak menimpa file yang sudah ada (idempoten, `--force` untuk menimpa).

Run: `python3 tools/seed_agents.py && ls agents | wc -l`
Expected: `18`

- [ ] **Step 5: Test lulus + commit**

Run: `python3 -m unittest tests.test_profiles -v`
Expected: PASS

```bash
git add -A && git commit -m "feat: profil 18 kepala divisi, seed, POLICY perusahaan"
```

---

### Task 3: Audit log

**Files:**
- Create: `core/audit.py`, `tests/test_audit.py`

**Interfaces:**
- Consumes: skema `audit` (Task 1).
- Produces: `audit.log(conn, actor: str, action: str, detail: dict) -> int` (id baris); `audit.recent(conn, n: int = 50) -> list[dict]` terbaru dulu, `detail` sudah ter-parse dict.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_audit.py
import unittest, tempfile, os
from core import db, audit

class TestAudit(unittest.TestCase):
    def test_log_and_recent(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
            audit.log(conn, "marketing", "send_message", {"thread": 1})
            audit.log(conn, "bos", "kill_switch", {"scope": "global"})
            rows = audit.recent(conn, 10)
            self.assertEqual(rows[0]["actor"], "bos")
            self.assertEqual(rows[1]["detail"]["thread"], 1)
```

- [ ] **Step 2: Jalankan, pastikan gagal** — Run: `python3 -m unittest tests.test_audit -v`, Expected: FAIL import.
- [ ] **Step 3: Implementasi** — `ts` ISO UTC, `detail` JSON dump, commit langsung (audit tidak boleh hilang karena transaksi lain rollback).
- [ ] **Step 4: Test lulus** — Run sama, Expected: PASS.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "feat: audit log append-only"`

---

### Task 4: Bus pesan antar agent

**Files:**
- Create: `core/bus.py`, `tests/test_bus.py`

**Interfaces:**
- Consumes: skema threads/messages (Task 1), `audit.log` (Task 3).
- Produces: `bus.create_thread(conn, created_by, title, participants: list[str]) -> int`; `bus.send_message(conn, thread_id, sender, recipient, kind, body, max_turns) -> int` melempar `bus.ThreadClosed` bila thread tertutup atau giliran habis (dan menutup thread); `bus.inbox(conn, agent_id) -> list[dict]` pesan belum dibaca untuk agent itu, lama dulu; `bus.mark_read(conn, agent_id, message_ids)`; `bus.thread_messages(conn, thread_id) -> list[dict]`; `bus.list_threads(conn, limit=50) -> list[dict]` dengan peserta dan pesan terakhir.

Aturan giliran: `turn_count` naik tiap pesan `chat` antar agent (pesan `bos`/`manajer`/`system` tidak memotong giliran). Cek-dan-naik dalam satu transaksi `BEGIN IMMEDIATE` supaya race dua agent tidak meloloskan pesan ke-13 (Review Focus 4).

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_bus.py
import unittest, tempfile, os
from core import db, bus

class TestBus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name,"t.db"))
        db.init_schema(self.conn)
    def tearDown(self): self.tmp.cleanup()

    def test_send_inbox_read(self):
        t = bus.create_thread(self.conn, "bos", "Riset tren",
                              ["marketing","research"])
        bus.send_message(self.conn, t, "marketing", "research",
                         "chat", "Ada tren apa minggu ini?", max_turns=12)
        inbox = bus.inbox(self.conn, "research")
        self.assertEqual(len(inbox), 1)
        bus.mark_read(self.conn, "research", [inbox[0]["id"]])
        self.assertEqual(bus.inbox(self.conn, "research"), [])

    def test_turn_cap_closes_thread(self):
        t = bus.create_thread(self.conn, "marketing", "Loop",
                              ["marketing","finance"])
        for i in range(12):
            a, b = ("marketing","finance") if i % 2 == 0 else ("finance","marketing")
            bus.send_message(self.conn, t, a, b, "chat", f"pesan {i}", max_turns=12)
        with self.assertRaises(bus.ThreadClosed):
            bus.send_message(self.conn, t, "marketing", "finance",
                             "chat", "satu lagi", max_turns=12)

    def test_bos_message_free(self):
        t = bus.create_thread(self.conn, "bos", "Arahan", ["marketing"])
        for _ in range(15):
            bus.send_message(self.conn, t, "bos", "marketing",
                             "chat", "lanjut", max_turns=12)  # tidak melempar
```

- [ ] **Step 2: Jalankan, pastikan gagal** — `python3 -m unittest tests.test_bus -v`, FAIL import.
- [ ] **Step 3: Implementasi `core/bus.py`** sesuai interface; tiap `send_message` menulis audit `send_message`.
- [ ] **Step 4: Test lulus** — PASS (3 tests).
- [ ] **Step 5: Commit** — `feat: bus pesan antar agent dengan maks giliran`

---

### Task 5: Budget hard-stop

**Files:**
- Create: `core/budget.py`, `tests/test_budget.py`

**Interfaces:**
- Consumes: skema `budget` (Task 1), config budget.
- Produces: `budget.budget_day(now: datetime, reset_hour_wib: int = 7) -> str` (tanggal WIB hari budget, format `YYYY-MM-DD`; sebelum 07:00 WIB masuk hari sebelumnya); `budget.try_consume_llm(conn, agent_id, cfg, now=None) -> bool`; `budget.try_consume_message(conn, agent_id, cfg, now=None) -> bool`; `budget.remaining(conn, agent_id, cfg, now=None) -> dict` `{llm_calls, messages, global_llm_calls}` sisa; `budget.top_up(conn, agent_id, extra_llm: int, now=None)`.

`now` selalu timezone-aware; konversi ke Asia/Jakarta di dalam fungsi (Review Focus 3). Konsumsi atomik: `INSERT ... ON CONFLICT DO UPDATE ... WHERE` atau transaksi IMMEDIATE, tidak ada cek-lalu-tulis terpisah. Cap per agent dari `agent.json` bila ada (`budget_llm_calls`), selain itu config. Untuk kesederhanaan interface, `cfg` adalah dict budget efektif agent yang sudah digabung pemanggil: `{llm_calls_per_agent_day, messages_per_agent_day, global_llm_calls_day, reset_hour_wib}`.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_budget.py
import unittest, tempfile, os
from datetime import datetime, timezone, timedelta
from core import db, budget

CFG = {"llm_calls_per_agent_day": 3, "messages_per_agent_day": 2,
       "global_llm_calls_day": 4, "reset_hour_wib": 7}
WIB = timezone(timedelta(hours=7))

class TestBudget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name,"t.db"))
        db.init_schema(self.conn)
    def tearDown(self): self.tmp.cleanup()

    def test_day_boundary_0700_wib(self):
        before = datetime(2026,12,10,6,59,tzinfo=WIB)
        after  = datetime(2026,12,10,7,0,tzinfo=WIB)
        self.assertEqual(budget.budget_day(before), "2026-12-09")
        self.assertEqual(budget.budget_day(after), "2026-12-10")
        # UTC input dikonversi benar: 00:30 UTC = 07:30 WIB
        self.assertEqual(budget.budget_day(
            datetime(2026,12,10,0,30,tzinfo=timezone.utc)), "2026-12-10")

    def test_agent_and_global_caps(self):
        now = datetime(2026,12,10,10,0,tzinfo=WIB)
        for _ in range(3):
            self.assertTrue(budget.try_consume_llm(self.conn,"marketing",CFG,now))
        self.assertFalse(budget.try_consume_llm(self.conn,"marketing",CFG,now))
        self.assertTrue(budget.try_consume_llm(self.conn,"finance",CFG,now))
        # global cap 4 tercapai
        self.assertFalse(budget.try_consume_llm(self.conn,"finance",CFG,now))

    def test_top_up_and_remaining(self):
        now = datetime(2026,12,10,10,0,tzinfo=WIB)
        for _ in range(3):
            budget.try_consume_llm(self.conn,"marketing",CFG,now)
        budget.top_up(self.conn,"marketing",2,now)
        self.assertTrue(budget.try_consume_llm(self.conn,"marketing",CFG,now))
        self.assertEqual(budget.remaining(self.conn,"marketing",CFG,now)["llm_calls"], 1)
```

- [ ] **Step 2: Jalankan, pastikan gagal** — `python3 -m unittest tests.test_budget -v`, FAIL import.
- [ ] **Step 3: Implementasi `core/budget.py`** sesuai interface.
- [ ] **Step 4: Test lulus** — PASS (3 tests).
- [ ] **Step 5: Commit** — `feat: budget hard-stop per agent dan global, reset 07:00 WIB`

---

### Task 6: Antrian LLM dan klien lane

**Files:**
- Create: `core/llm.py`, `tests/test_llm.py`

**Interfaces:**
- Consumes: config `lane`, `audit.log`.
- Produces: `llm.LLMResult` dataclass `(content: str, tokens_in: int, tokens_out: int, lane: str)`; `llm.LaneError(Exception)` dengan atribut `status: int|None`; `llm.call_lane(lane_cfg: dict, messages: list[dict], timeout=120) -> LLMResult`; `llm.LLMQueue(lane_cfg, conn, max_attempts=3)` dengan `submit(priority: int, agent_id: str, messages) -> concurrent.futures.Future`, `start()`, `stop()`. Prioritas kecil = duluan: `PRIO_BOS=0, PRIO_APPROVAL=1, PRIO_TASK=2, PRIO_HEARTBEAT=3`.

Lane mock untuk test dan dev offline: `lane_cfg["url"] == "mock://"` membuat `call_lane` mengembalikan isi dari `lane_cfg["mock_replies"]` (list, diambil berurutan, habis = balasan tidur default) tanpa network. Lane asli: POST `{url}/chat/completions` OpenAI-compatible, header Authorization dari env `api_key_env` bila diisi. HTTP 429/5xx/timeout = `LaneError`; queue retry dengan backoff (2s, 8s, 30s, bisa di-inject untuk test lewat `backoff=[0,0,0]`), lalu pindah `fallback_urls` bila ada, terakhir Future melempar `LaneError`. Panggilan gagal tidak memotong budget — pemotongan budget urusan pemanggil setelah sukses (Review Focus 2).

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_llm.py
import unittest, tempfile, os
from core import db, llm

class TestLLM(unittest.TestCase):
    def test_mock_lane(self):
        cfg = {"url":"mock://","model":"mock","mock_replies":["halo"]}
        r = llm.call_lane(cfg, [{"role":"user","content":"hai"}])
        self.assertEqual(r.content, "halo")

    def test_queue_priority_and_retry_exhaustion(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
            cfg = {"url":"mock://","model":"mock","mock_replies":["A","B"]}
            q = llm.LLMQueue(cfg, conn, backoff=[0,0,0]); q.start()
            try:
                f_low  = q.submit(llm.PRIO_HEARTBEAT, "finance",
                                  [{"role":"user","content":"x"}])
                f_high = q.submit(llm.PRIO_BOS, "marketing",
                                  [{"role":"user","content":"x"}])
                self.assertEqual(f_high.result(timeout=5).content, "A")
                self.assertEqual(f_low.result(timeout=5).content, "B")
            finally:
                q.stop()
```

Catatan test prioritas: kedua submit harus masuk antrian sebelum worker mengambil; implementasi test boleh memakai lane mock yang menunggu event, atau submit saat queue belum `start()` lalu start. Pilih cara kedua di test final: buat queue, submit dua-duanya, baru `start()`.

- [ ] **Step 2: Jalankan, pastikan gagal** — `python3 -m unittest tests.test_llm -v`, FAIL import.
- [ ] **Step 3: Implementasi `core/llm.py`** — `queue.PriorityQueue` dengan counter penyeimbang, satu worker thread, audit `llm_call` (agent, lane, token, durasi) dan `llm_error` per percobaan gagal.
- [ ] **Step 4: Test lulus** — PASS.
- [ ] **Step 5: Commit** — `feat: antrian LLM prioritas dengan backoff dan lane mock`

---

### Task 7: Aksi terstruktur agent

**Files:**
- Create: `core/actions.py`, `tests/test_actions.py`

**Interfaces:**
- Produces: `actions.Action` dataclass `(type: str, params: dict)`; `actions.parse_action(text: str) -> Action` melempar `actions.ActionInvalid`; `actions.ACTION_TYPES = {"send_message","report","update_memory","sleep"}` (Fase 0; task/tool menyusul Fase 1-2 dan parser menolak tipe di luar daftar).

Format yang diminta ke agent: satu blok JSON `{"action": "...", ...}` boleh dibungkus code fence. Parameter per tipe:
- `send_message`: `to` (id agent tujuan), `thread_id` (int, boleh null untuk thread baru), `title` (wajib bila thread baru), `body`.
- `report`: `title`, `body` (laporan ke Bos).
- `update_memory`: `append` (teks ditambah ke MEMORY.md agent, maks 2000 char).
- `sleep`: `reason` opsional.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_actions.py
import unittest
from core import actions

class TestActions(unittest.TestCase):
    def test_parse_fenced(self):
        a = actions.parse_action('```json\n{"action":"sleep","reason":"beres"}\n```')
        self.assertEqual(a.type, "sleep")

    def test_parse_send_message(self):
        a = actions.parse_action(
            '{"action":"send_message","to":"research","thread_id":null,'
            '"title":"Tren","body":"Ada apa?"}')
        self.assertEqual(a.params["to"], "research")

    def test_rejects_unknown_and_garbage(self):
        for bad in ['{"action":"exec","cmd":"rm -rf /"}', 'halo bos',
                    '{"action":"send_message","to":"research"}']:
            with self.assertRaises(actions.ActionInvalid):
                actions.parse_action(bad)
```

- [ ] **Step 2: Jalankan, pastikan gagal** — `python3 -m unittest tests.test_actions -v`, FAIL import.
- [ ] **Step 3: Implementasi `core/actions.py`** — ekstrak JSON pertama yang valid, validasi tipe dan parameter wajib, potong body maks 8000 char.
- [ ] **Step 4: Test lulus** — PASS (3 tests).
- [ ] **Step 5: Commit** — `feat: parser aksi terstruktur agent Fase 0`

---

### Task 8: Konteks tick dan heartbeat scheduler

**Files:**
- Create: `core/context.py`, `core/heartbeat.py`, `tests/test_heartbeat.py`

**Interfaces:**
- Consumes: profiles (2), bus (4), budget (5), llm (6), actions (7), audit (3), POLICY.md.
- Produces:
  - `context.build_messages(profile, policy_text, inbox, budget_left, step_results) -> list[dict]` pesan system+user untuk lane. System berisi IDENTITY, SOUL, POLICY, format aksi, daftar rekan kepala divisi. User berisi MEMORY (maks 4000 char terakhir), inbox belum dibaca, sisa budget, hasil langkah sebelumnya dalam bangun ini.
  - `heartbeat.is_quiet(now_wib: datetime, cfg) -> bool` — jam tenang: 23:00-06:00 WIB atau weekend (Sabtu/Minggu) di luar 08:00-20:00.
  - `heartbeat.Scheduler(conn, cfg, queue, agents_dir, policy_text)` dengan `wake(agent_id, reason, priority=PRIO_HEARTBEAT)`, `run_wake(agent_id, reason) -> dict` (ringkasan: langkah, aksi, berhenti karena apa), `start()`, `stop()`, `kill(agent_id|None)`, `revive(agent_id)`.

Perilaku `run_wake` (inti otonomi, semua aturan spec di sini):
1. Agent `killed` atau kill-switch global aktif: tidak jalan, audit `wake_skipped`. Agent lain tidak bisa membangunkan agent killed.
2. Budget efektif agent = config global digabung override `agent.json`
   (`budget_llm_calls`), dibaca ulang tiap wake (bukan di-cache saat
   init) supaya perubahan config langsung berlaku. Loop maks
   `max_steps_per_wake` (8) langkah. Tiap langkah: cek budget LLM (habis = status `budget_out`, berhenti); rakit konteks; submit ke antrian; tunggu hasil (timeout 180s); sukses = potong budget; parse aksi (invalid: 1x retry format dengan pesan koreksi, lalu berhenti); audit `agent_action` sebelum eksekusi aksi; eksekusi aksi; `sleep` mengakhiri loop.
3. Eksekusi aksi Fase 0: `send_message` cek budget pesan, kirim via bus, bangunkan penerima (prioritas task) kecuali penerima = diri sendiri (anti-loop: tidak bangunkan diri); `report` = pesan kind `report` ke `bos` di thread laporan khusus; `update_memory` append ke MEMORY.md agent dengan cap ukuran file 64KB.
4. Inbox yang sudah masuk konteks ditandai read setelah langkah pertama sukses, supaya reboot di tengah loop tidak memproses ulang dari nol tapi juga tidak kehilangan pesan yang belum sempat dibaca (Review Focus 1: pesan hanya read setelah LLM sukses menjawab langkah yang memuatnya).
5. Scheduler thread: tiap 60 detik cek agent yang jatuh tempo tick rutin (interval dari agent.json, digeser per divisi, jam tenang memakai `quiet_hours`), enqueue wake. Wake dari pesan Bos prioritas `PRIO_BOS`.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_heartbeat.py
import unittest, tempfile, os, json
from datetime import datetime, timezone, timedelta
from core import db, bus, llm, heartbeat

WIB = timezone(timedelta(hours=7))

def make_company(d, mock_replies):
    agents = os.path.join(d, "agents")
    for div, name in [("marketing","Nadia"), ("research","Raka")]:
        os.makedirs(os.path.join(agents, div))
        open(os.path.join(agents,div,"IDENTITY.md"),"w").write(f"# {name}")
        open(os.path.join(agents,div,"SOUL.md"),"w").write("Faktual.")
        open(os.path.join(agents,div,"MEMORY.md"),"w").write("")
        json.dump({"name":name,"heartbeat_hours":2},
                  open(os.path.join(agents,div,"agent.json"),"w"))
    conn = db.connect(os.path.join(d,"t.db")); db.init_schema(conn)
    cfg = db.load_config("/nonexistent")
    lane = {"url":"mock://","model":"mock","mock_replies":mock_replies}
    q = llm.LLMQueue(lane, conn, backoff=[0,0,0]); q.start()
    sched = heartbeat.Scheduler(conn, cfg, q, agents, "POLICY TEST")
    return conn, q, sched

class TestHeartbeat(unittest.TestCase):
    def test_agent_messages_peer_then_sleeps(self):
        with tempfile.TemporaryDirectory() as d:
            replies = [
              '{"action":"send_message","to":"research","thread_id":null,'
              '"title":"Tren","body":"Ada tren apa?"}',
              '{"action":"sleep","reason":"sudah delegasi"}']
            conn, q, sched = make_company(d, replies)
            try:
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 2)
                self.assertEqual(len(bus.inbox(conn, "research")), 1)
            finally: q.stop()

    def test_budget_stops_loop(self):
        with tempfile.TemporaryDirectory() as d:
            replies = ['{"action":"report","title":"x","body":"y"}'] * 20
            conn, q, sched = make_company(d, replies)
            sched.cfg["budget"]["llm_calls_per_agent_day"] = 3
            try:
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 3)
                self.assertEqual(out["stopped"], "budget")
            finally: q.stop()

    def test_killed_agent_does_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            conn, q, sched = make_company(d, ['{"action":"sleep"}'])
            try:
                sched.kill("marketing")
                out = sched.run_wake("marketing", "test")
                self.assertEqual(out["steps"], 0)
            finally: q.stop()

    def test_quiet_hours(self):
        cfg = db.load_config("/nonexistent")
        self.assertTrue(heartbeat.is_quiet(
            datetime(2026,12,10,2,0,tzinfo=WIB), cfg))    # Kamis 02:00
        self.assertFalse(heartbeat.is_quiet(
            datetime(2026,12,10,10,0,tzinfo=WIB), cfg))   # Kamis 10:00
        self.assertTrue(heartbeat.is_quiet(
            datetime(2026,12,12,22,0,tzinfo=WIB), cfg))   # Sabtu 22:00
```

- [ ] **Step 2: Jalankan, pastikan gagal** — `python3 -m unittest tests.test_heartbeat -v`, FAIL import.
- [ ] **Step 3: Implementasi `core/context.py` + `core/heartbeat.py`** sesuai perilaku di atas. Status agent di tabel `agents` diperbarui tiap transisi (awake saat loop, sleeping selesai, budget_out, killed).
- [ ] **Step 4: Test lulus** — PASS (4 tests).
- [ ] **Step 5: Commit** — `feat: heartbeat otonom loop terbatas dengan anti-loop dan budget`

---

### Task 9: Auth token dan HTTP API

**Files:**
- Create: `core/auth.py`, `server.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: semua core Task 1-8.
- Produces: `auth.hash_token(token: str) -> str` (sha256 hex); `auth.check(cfg, header_value) -> str|None` mengembalikan scope `"bos"`/`"manajer"`/None; `auth.RateLimiter(per_minute)` dengan `allow(key) -> bool`.
- `server.py`: `main()` membaca config, init DB, seed baris `agents` dari folder profil, start antrian + scheduler, serve HTTP di `cfg["port"]`. Handler bisa dibuat tanpa network untuk test lewat `server.make_handler(app)` dan `app` objek berisi conn/cfg/queue/scheduler.

Endpoint Fase 0 (semua wajib token kecuali `GET /api/health`):

| Method | Path | Scope | Fungsi |
|---|---|---|---|
| GET | `/api/health` | publik | `{ok, agents, queue}` tanpa data sensitif |
| GET | `/api/status` | bos, manajer | ringkasan: agent+status+budget sisa, thread terbuka, kill switch |
| GET | `/api/agents` | bos, manajer | 18 kepala + status + budget |
| GET | `/api/threads` | bos, manajer | daftar thread terbaru |
| GET | `/api/threads/<id>` | bos, manajer | isi thread |
| POST | `/api/threads` | bos, manajer | buat thread brief `{title, to, body}` lalu bangunkan penerima |
| POST | `/api/threads/<id>/message` | bos, manajer | nimbrung `{body}`, bangunkan peserta agent |
| GET | `/api/audit?n=50` | bos, manajer | audit terbaru |
| POST | `/api/agents/<id>/wake` | bos | bangunkan paksa |
| POST | `/api/agents/<id>/kill` / `revive` | bos | kill/revive per agent |
| POST | `/api/agents/<id>/topup` | bos | `{extra_llm}` tambah jatah hari ini |
| POST | `/api/kill-switch` | bos | `{on: bool}` global |

Token salah/tidak ada = 401, scope kurang = 403, rate limit lewat = 429 (Review Focus 5). Token disimpan di config sebagai hash saja; token asli dibuat saat deploy (Task 12) dan diberikan ke Sofyan lewat chat, tidak di-commit.

- [ ] **Step 1: Tulis test gagal**

```python
# tests/test_api.py
import unittest, tempfile, os, json, threading, urllib.request, urllib.error
from core import db, auth
import server

class TestApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = db.load_config("/nonexistent")
        cfg["port"] = 0  # port bebas untuk test
        cfg["db_path"] = os.path.join(self.tmp.name, "t.db")
        cfg["agents_dir"] = os.path.join(self.tmp.name, "agents")
        cfg["lane"] = {"url":"mock://","model":"mock",
                       "mock_replies":['{"action":"sleep"}']*50}
        cfg["auth"]["bos_token_hash"] = auth.hash_token("bos-secret")
        cfg["auth"]["manager_token_hash"] = auth.hash_token("mgr-secret")
        os.makedirs(cfg["agents_dir"])
        self.app, self.httpd = server.build_app(cfg)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def tearDown(self):
        self.httpd.shutdown(); self.app.stop(); self.tmp.cleanup()

    def call(self, method, path, token=None, body=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type":"application/json",
                     **({"Authorization":f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_auth_scopes(self):
        self.assertEqual(self.call("GET","/api/status")[0], 401)
        self.assertEqual(self.call("GET","/api/status","salah")[0], 401)
        self.assertEqual(self.call("GET","/api/status","mgr-secret")[0], 200)
        # manajer tidak bisa kill switch
        self.assertEqual(self.call("POST","/api/kill-switch",
                                   "mgr-secret",{"on":True})[0], 403)
        self.assertEqual(self.call("POST","/api/kill-switch",
                                   "bos-secret",{"on":True})[0], 200)
```

`server.build_app(cfg) -> (app, httpd)` adalah interface yang dipin test ini; `app.stop()` menghentikan scheduler dan antrian.

- [ ] **Step 2: Jalankan, pastikan gagal** — `python3 -m unittest tests.test_api -v`, FAIL import.
- [ ] **Step 3: Implementasi `core/auth.py` + `server.py`** sesuai tabel endpoint. JSON response selalu; error `{error: "..."}`.
- [ ] **Step 4: Test lulus** — PASS.
- [ ] **Step 5: Commit** — `feat: HTTP API dengan token scope bos/manajer dan rate limit`

---

### Task 10: UI dashboard

**Files:**
- Create: `static/index.html`, `static/app.js`, `static/style.css`
- Modify: `server.py` (serve static di `/`, `/static/*`)

**Interfaces:**
- Consumes: endpoint Task 9. UI menyimpan token Bos di `localStorage` setelah Sofyan memasukkannya sekali lewat form login sederhana; semua fetch memakai header Authorization.

Isi satu halaman:
- Header: nama perusahaan, status kill switch (tombol toggle, konfirmasi), jam WIB, indikator lane.
- Grid 18 kepala divisi: nama, divisi, status (bangun/tidur/budget habis/killed) dengan warna, bar budget LLM hari ini, tombol bangunkan/kill per agent.
- Panel thread: daftar thread terbaru, klik membuka isi, form nimbrung sebagai Bos, form brief baru (pilih divisi tujuan, judul, isi).
- Panel audit: 50 aksi terakhir.
- Auto-refresh status tiap 15 detik. Bahasa Indonesia, tanpa emoji sebagai ikon, tema gelap netral dengan aksen emas `#e8b84b` (identitas visual Sofyan).

- [ ] **Step 1: Tulis UI** (HTML/CSS/JS vanilla, tanpa build step).
- [ ] **Step 2: Serve static dari server.py** dengan path traversal ditolak (test manual: `curl localhost:8096/../config.json` harus 404).
- [ ] **Step 3: Verifikasi visual** — jalankan server lokal dengan lane mock, screenshot halaman (login, dashboard, thread) dan periksa: 18 kartu tampil, status terbaca, tidak ada overflow di lebar HP 390px.
- [ ] **Step 4: Commit** — `feat: UI dashboard org chart, thread, audit, kill switch`

---

### Task 11: Test end-to-end fondasi

**Files:**
- Create: `tests/test_e2e.py`

**Interfaces:**
- Consumes: semua task sebelumnya lewat `server.build_app` dan lane mock.

Skenario yang dipin:
1. Bos brief marketing lewat API -> marketing bangun, kirim pesan ke research -> research bangun, balas -> thread berisi urutan yang benar, audit lengkap (brief, dua wake, dua send_message), budget kedua agent berkurang sesuai panggilan.
2. Budget habis di tengah rantai: agent berhenti dengan status `budget_out`, tidak ada panggilan LLM tambahan.
3. Kill switch global menyala: wake berikutnya tidak menjalankan langkah apa pun; dimatikan lagi, agent jalan lagi.
4. Restart proses (build_app ulang di DB yang sama): inbox belum terbaca tetap ada, agent tidak mengulang pesan yang sudah terkirim (Review Focus 1).

- [ ] **Step 1: Tulis test e2e** memakai mock replies berurutan per skenario.
- [ ] **Step 2: Jalankan** — `python3 -m unittest tests.test_e2e -v`, perbaiki sampai PASS.
- [ ] **Step 3: Jalankan semua test** — `python3 -m unittest discover -s tests -v`, Expected: semua PASS.
- [ ] **Step 4: Commit** — `test: end-to-end fondasi Noir Company`

---

### Task 12: Deploy hidup di company.noirstudio.web.id

**Files:**
- Create: `tools/run.sh` (start server detached dengan log persisten), `docs/deploy.md`
- Modify: `config.json` (lane 9Router asli, hash token; token asli tidak di-commit, config produksi di `config.local.json` gitignored)

Langkah (dijalankan Noir, diverifikasi, dilaporkan ke Sofyan):
- [ ] Generate token Bos dan manajer acak, simpan hash di `config.local.json`, token asli disampaikan ke Sofyan di chat sekali.
- [ ] Lane diarahkan ke 9Router (`agnes/agnes-3.0-flash`), uji satu panggilan nyata lewat antrian.
- [ ] Server jalan detached di VM (`setsid`, log di `~/workspace/noir-company/logs/`), health lokal 200.
- [ ] Ingress tunnel + DNS: CNAME `company.noirstudio.web.id` proxied ke tunnel, ingress ke port 8096. Backup config tunnel sebelum ubah, verifikasi hostname lama (sefy.my.id, kantorv3, noir, 9router) tetap 200 setelah perubahan.
- [ ] Verifikasi publik: `GET /api/health` 200, `GET /api/status` tanpa token 401, dengan token manajer 200, kill switch dengan token manajer 403.
- [ ] Uji hidup pertama: Bos brief satu divisi aktif lewat API, agent membalas dan/atau mendelegasikan, thread terlihat di UI, budget tercatat. Laporkan bukti (thread id, audit) ke Sofyan.
- [ ] Commit docs deploy + update README status Fase 0 selesai.

---

## Roadmap fase berikutnya (plan terpisah)

- **Fase 1 — Kerja dengan pagar:** task board + delegasi task, tool tier baca/tulis dengan root allowlist dan lock folder, approval queue 4 kind + notifikasi relay ke chat, digest pagi. Plan ditulis setelah Fase 0 hidup dan pola obrolan agent terlihat nyata.
- **Fase 2 — Eksekusi teknis:** tool tier eksekusi allowlist + sandbox cwd + timeout, tier keluar selalu approval, uji kill switch di tengah eksekusi.
- **Fase 3 — Manajer Muse:** endpoint MCP (company_status, brief_agent, read_thread, list_tasks), integrasi goal Sofyan, migrasi bertahap kerja digital (konten, riset, marketing) dari cron lama ke kepala divisi atas kata Sofyan.
