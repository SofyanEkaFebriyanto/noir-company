# Noir Muse MCP Discussion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Owner cukup chat biasa di grup Telegram khusus; akun-akun Muse eksternal (1 akun = 1 divisi) berdiskusi adaptif lewat MCP Noir sampai kesimpulan, pemilik mengerjakan task, moderator me-review, final diposting ke grup.

**Architecture:** Server Noir (STB) tetap menjadi MCP Hub + state machine diskusi yang sudah ada (`discussions`/`tasks`/`bus`). Ditambah: scope token per divisi, tool MCP divisi termasuk `discussion_wait` long-poll yang diatur server, flag `external_mode`, cabang review eksternal di heartbeat, dan pemicu chat-biasa + posting laporan final di gateway Telegram. Lane internal tidak ikut menjadi aktor dalam diskusi eksternal; semua jalur lama tidak berubah perilakunya.

**Tech Stack:** Python 3.12+ stdlib only (urllib, sqlite3, threading), unittest, MCP JSON-RPC 2.0 yang sudah ada di `core/mcp.py`, Telegram Bot API long-polling yang sudah ada di `core/telegram.py`.

**Spec:** `docs/superpowers/specs/2026-12-13-noir-muse-mcp-discussion-design.md`

## Global Constraints

- Python stdlib saja; nol dependency baru (aturan repo di `CONTRIBUTING.md`).
- Token disimpan sebagai hash SHA-256 saja (`core/auth.hash_token`); nilai asli token tidak pernah masuk repo, log, atau audit.
- `discussion_wait`: `timeout_s` default 25, maksimum 50 (spec); handler HTTP MCP menaikkan socket timeout koneksi ke 120 detik agar long-poll tidak dipotong `Handler.timeout = 30` yang sudah ada.
- Peserta diskusi adaptif: maksimum 4, ronde 2 (proposal → kritik), total diskusi terbuka maksimum 3 (cap `discussions.start` yang sudah ada, dipakai bersama internal+eksternal).
- Approval, kill switch, dan topup budget tidak tersedia untuk scope divisi maupun Telegram, dalam bentuk apa pun.
- Identitas aktor MCP selalu dari scope token (`divisi:<division>`), tidak pernah dari argumen.
- Jalur internal (`brief_company`, lane, heartbeat notify) perilakunya tidak berubah; diskusi eksternal tidak pernah memanggil `prompt_discussion_turn`/`notify_agent`.
- Semua perubahan skema mengikuti pola migrasi yang sudah ada di `core/db.init_schema` (ALTER TABLE ADD COLUMN bila kolom belum ada).
- Test suite memakai `python3 -m unittest discover -s tests -v`; angka awal plan ini: 172 tests. Penambahan per task dihitung dari kasus di bawah: Task 1 +3, Task 2 +2, Task 3 +2, Task 4 +3, Task 5 +3, Task 6 +2, Task 7 +2 (di `tests/test_telegram.py`), Task 8 +1 = **18 test baru, total akhir 190**.
- Repo ini All Rights Reserved; setiap task diakhiri commit sendiri dengan prefix `feat:`/`test:`/`docs:` mengikuti gaya history.

---

### Task 1: Scope token divisi di auth

**Files:**
- Modify: `core/auth.py:13-25`
- Modify: `core/db.py:93-97` (default `auth`)
- Test: Create `tests/test_muse_discussion.py`

**Interfaces:**
- Consumes: `hash_token(token) -> hex str`, `check(cfg, header) -> "bos"|"manajer"|None`
- Produces: `check(cfg, header) -> "bos"|"manajer"|"divisi:<division>"|None`; config `cfg["auth"]["division_token_hashes"] = {division: sha256hex}` (default `{}`)

- [ ] **Step 1: Write the failing test**

```python
import unittest, tempfile, os, json
from core import auth, bus, db, discussions, tasks


class TestDivisionAuth(unittest.TestCase):
    CFG = {"auth": {
        "bos_token_hash": auth.hash_token("bos-tok"),
        "manager_token_hash": auth.hash_token("mgr-tok"),
        "division_token_hashes": {
            "research": auth.hash_token("tok-research"),
            "marketing": auth.hash_token("tok-marketing")}}}

    def test_division_token_scope(self):
        self.assertEqual(
            auth.check(self.CFG, "Bearer tok-research"),
            "divisi:research")
        self.assertEqual(
            auth.check(self.CFG, "Bearer tok-marketing"),
            "divisi:marketing")

    def test_unknown_token_none(self):
        self.assertIsNone(auth.check(self.CFG, "Bearer salah"))
        self.assertIsNone(auth.check(self.CFG, ""))
        self.assertIsNone(auth.check(self.CFG, None))

    def test_bos_and_manager_scopes_unchanged(self):
        self.assertEqual(auth.check(self.CFG, "Bearer bos-tok"), "bos")
        self.assertEqual(auth.check(self.CFG, "Bearer mgr-tok"),
                         "manajer")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestDivisionAuth -v`
Expected: `test_division_token_scope` FAIL (None != "divisi:research")

- [ ] **Step 3: Write minimal implementation**

Di `core/db.py` default auth tambahkan `"division_token_hashes": {},`.
Di `core/auth.py` `check()`, setelah cek manajer dan sebelum `return None`:

```python
    divisions = auth_cfg.get("division_token_hashes") or {}
    for division, expected in divisions.items():
        if expected and hmac.compare_digest(digest, expected):
            return f"divisi:{division}"
```

Ubah docstring menjadi: `"""Kembalikan 'bos'/'manajer'/'divisi:<divisi>' atau None."""`

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_muse_discussion.TestDivisionAuth -v`
Expected: 3 tests PASS

- [ ] **Step 5: Commit**

```bash
git add core/auth.py core/db.py tests/test_muse_discussion.py
git commit -m "feat: scope token divisi untuk akun Muse eksternal"
```

### Task 2: Kolom external_mode + flag start()

**Files:**
- Modify: `core/db.py` (DDL `discussions` + migrasi di `init_schema` setelah blok brief_mode)
- Modify: `core/discussions.py:204-235` (`start`) — signature persis saat ini:
  `start(conn, topic, participants, moderator=None, rounds=None, created_by="bos", cfg=None, brief_mode=False)`
- Test: `tests/test_muse_discussion.py` (tambah class)

**Interfaces:**
- Consumes: `start(..., brief_mode=bool)` dari Task brief yang sudah ada
- Produces: `start(..., brief_mode=False, external_mode=False)`; kolom `discussions.external_mode INTEGER DEFAULT 0`; baris diskusi terbaca via `discussions.get()` dengan key `external_mode` (0/1)

- [ ] **Step 1: Write the failing test**

```python
import os
from core import db, discussions

OLD_DISCUSSIONS_DDL = """
CREATE TABLE discussions(
  id INTEGER PRIMARY KEY, thread_id INTEGER, topic TEXT,
  moderator TEXT, participants TEXT, rounds INTEGER,
  current_round INTEGER DEFAULT 1, turn_index INTEGER DEFAULT 0,
  status TEXT DEFAULT 'jalan', conclusion TEXT, task_id INTEGER,
  created_by TEXT, created_at TEXT, updated_at TEXT);"""


class TestExternalSchema(unittest.TestCase):
    def test_external_mode_column_and_migration(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db"))
            conn.executescript(OLD_DISCUSSIONS_DDL)
            db.init_schema(conn)
            cols = {r["name"] for r in conn.execute(
                "PRAGMA table_info(discussions)").fetchall()}
            self.assertIn("external_mode", cols)
            self.assertIn("brief_mode", cols)

    def test_start_external_flag(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, "t.db"))
            db.init_schema(conn)
            did, _ = discussions.start(
                conn, "Brief eksternal", ["research", "marketing"],
                moderator="research", rounds=1, created_by="bos",
                brief_mode=True, external_mode=True)
            disc = discussions.get(conn, did)
            self.assertEqual(disc["external_mode"], 1)
            self.assertEqual(disc["brief_mode"], 1)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestExternalSchema -v`
Expected: FAIL — kolom tidak ada / TypeError argumen `external_mode`

- [ ] **Step 3: Write minimal implementation**

Di DDL `discussions` tambahkan `external_mode INTEGER DEFAULT 0,` setelah `brief_mode INTEGER DEFAULT 0,`. Di `init_schema`, setelah migrasi brief_mode:

```python
    if "external_mode" not in dcols:
        conn.execute(
            "ALTER TABLE discussions ADD COLUMN external_mode "
            "INTEGER DEFAULT 0")
```

Di `discussions.start`: tambah parameter `external_mode=False`; pada INSERT yang ada tambahkan kolom `external_mode` (sebelum `created_by`) dengan nilai `1 if external_mode else 0`; pada `audit.log` detail tambahkan `"external_mode": bool(external_mode)`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_muse_discussion.TestExternalSchema tests.test_discussions -v`
Expected: PASS (baru + lama)

- [ ] **Step 5: Commit**

```bash
git add core/db.py core/discussions.py tests/test_muse_discussion.py
git commit -m "feat: flag external_mode pada diskusi untuk sesi Muse"
```

### Task 3: Planner eksternal dari akun terdaftar

**Files:**
- Modify: `core/discussions.py` (setelah `start_brief`, sebelum `_row`)
- Test: `tests/test_muse_discussion.py` (tambah class)

**Interfaces:**
- Consumes: `plan_brief(text, candidates, cfg)` dengan candidates `{"division","name","active","profile_text"}`; `profiles.list_divisions`, `profiles.load_profile`
- Produces: `external_candidates(agents_dir, cfg) -> list[candidate]` (aktif = True untuk yang terdaftar) dan `start_external_brief(conn, text, agents_dir, created_by="bos", cfg=None) -> (discussion_id, plan)` dengan `brief_mode=True, external_mode=True`

- [ ] **Step 1: Write the failing test**

```python
class TestExternalPlanner(unittest.TestCase):
    def _agents(self, d):
        agents = os.path.join(d, "agents")
        for div, name, ident in [
                ("research", "Sinta", "Riset tren teknologi AI"),
                ("marketing", "Nadia", "Konten branding"),
                ("product", "Laras", "Prioritas goal"),
                ("finance", "Faris", "Saham emas")]:
            os.makedirs(os.path.join(agents, div))
            open(os.path.join(agents, div, "IDENTITY.md"), "w").write(
                f"# {name}\n{ident}")
            open(os.path.join(agents, div, "SOUL.md"), "w").write("x")
            open(os.path.join(agents, div, "MEMORY.md"), "w").write("")
            json.dump({"name": name}, open(os.path.join(
                agents, div, "agent.json"), "w"))
        return agents

    def test_candidates_only_registered_accounts(self):
        with tempfile.TemporaryDirectory() as d:
            agents = self._agents(d)
            cfg = {"auth": {"division_token_hashes": {
                "research": "h1", "marketing": "h2", "product": "h3"}}}
            cands = discussions.external_candidates(agents, cfg)
            self.assertEqual(
                sorted(c["division"] for c in cands),
                ["marketing", "product", "research"])
            self.assertTrue(all(c["active"] for c in cands))

    def test_start_external_brief_records_flags(self):
        with tempfile.TemporaryDirectory() as d:
            agents = self._agents(d)
            conn = db.connect(os.path.join(d, "t.db"))
            db.init_schema(conn)
            cfg = {"auth": {"division_token_hashes": {
                "research": "h1", "marketing": "h2", "product": "h3"}}}
            did, plan = discussions.start_external_brief(
                conn, "riset tren AI untuk konten", agents,
                created_by="bos", cfg=cfg)
            self.assertEqual(plan["moderator"], "product")
            disc = discussions.get(conn, did)
            self.assertEqual(
                (disc["brief_mode"], disc["external_mode"]), (1, 1))
            self.assertNotIn("finance", disc["participants"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestExternalPlanner -v`
Expected: FAIL — AttributeError `external_candidates`

- [ ] **Step 3: Write minimal implementation**

Tambahkan di `core/discussions.py` setelah `start_brief`:

```python
def external_candidates(agents_dir, cfg):
    """Kandidat planner dari akun Muse terdaftar (token divisi ada)."""
    registered = set(
        ((cfg or {}).get("auth", {}) or {}).get(
            "division_token_hashes") or {})
    out = []
    for div in profiles.list_divisions(agents_dir):
        if div not in registered:
            continue
        try:
            profile = profiles.load_profile(agents_dir, div)
        except Exception:
            continue
        skills_text = " ".join(profile.skills.values())
        out.append({
            "division": div,
            "name": profile.name,
            "active": True,
            "profile_text": f"{profile.identity} {profile.soul} "
                            f"{skills_text}",
        })
    return out


def start_external_brief(conn, text, agents_dir, created_by="bos",
                         cfg=None):
    """Brief Telegram -> diskusi antar-Muse. Pemanggil TIDAK memanggil
    prompt_discussion_turn (tidak ada lane internal yang dibangunkan)."""
    plan = plan_brief(text, external_candidates(agents_dir, cfg), cfg)
    discussion_id, _ = start(
        conn, str(text).strip(), plan["participants"],
        moderator=plan["moderator"], rounds=plan["rounds"],
        created_by=created_by, cfg=cfg, brief_mode=True,
        external_mode=True)
    return discussion_id, plan
```

Catatan: `plan_brief` menerima `cfg` berupa discussion cfg pada jalur lama; di sini `cfg` penuh aplikasi diteruskan — `plan_brief` hanya membaca kunci `brief_max_participants`/`max_participants`/`brief_rounds`/`max_rounds`/`default_rounds` dari dict yang sama, jadi pemanggil wajib meneruskan dict gabungan `{**(app.cfg.get("discussion") or {}), "auth": ...}` — sesuaikan di pemanggil (Task 7 telegram: `cfg={**app.cfg.get("discussion", {}), "auth": app.cfg.get("auth", {})}`; `external_candidates` membaca `cfg["auth"]`).

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_muse_discussion.TestExternalPlanner -v`
Expected: 2 tests PASS

- [ ] **Step 5: Commit**

```bash
git add core/discussions.py tests/test_muse_discussion.py
git commit -m "feat: planner adaptif dari akun Muse terdaftar"
```

### Task 4: Tool MCP divisi tahap 1 — speak/read/conclude/my_tasks/task_update

**Files:**
- Modify: `core/mcp.py` (`_TOOLS`, `_DIVISION_TOOLS`, `tool_defs`, `_dispatch`)
- Test: `tests/test_muse_discussion.py` (tambah class HTTP memakai `tests.test_mcp.McpBase`)

**Interfaces:**
- Consumes: scope `divisi:<d>` (Task 1); `discussions.reply(conn, id, division, body)`, `discussions.conclude(...)`, `discussions.transcript(conn, disc)`, `discussions.get`, `tasks.list_tasks(conn, status, owner)`, `tasks.update(conn, task_id, actor, status, result)`
- Produces: `_division_of(scope) -> str|None`; tool terdaftar untuk scope divisi pada task ini: `discussion_speak`, `discussion_read`, `discussion_conclude`, `my_tasks`, `task_update`

- [ ] **Step 1: Write the failing test**

```python
from tests.test_mcp import McpBase
from core import auth as auth_mod


class MuseBase(McpBase):
    def setUp(self):
        def activate(cfg, tmp):
            cfg["auth"]["division_token_hashes"] = {
                "research": auth_mod.hash_token("tok-research"),
                "marketing": auth_mod.hash_token("tok-marketing")}
        self.start(['{"action":"sleep"}'] * 20, cfg_extra=activate)

    def open_discussion(self):
        from core import discussions as disc_mod
        did, _ = disc_mod.start(
            self.app.conn, "Brief eksternal", ["research", "marketing"],
            moderator="research", rounds=1, created_by="bos",
            brief_mode=True, external_mode=True)
        return did


class TestMuseTools(MuseBase):
    def test_tools_list_division_subset(self):
        _, data = self.mcp("tools/list", token="tok-research")
        names = [t["name"] for t in data["result"]["tools"]]
        self.assertIn("discussion_speak", names)
        self.assertNotIn("company_status", names)
        self.assertNotIn("decide_approval", names)
        self.assertNotIn("brief_agent", names)

    def test_speak_enforces_turn_and_conclude(self):
        did = self.open_discussion()
        # marketing bukan giliran pertama (moderator research membuka)
        is_err, _ = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "nyela"}, token="tok-marketing")
        self.assertTrue(is_err)
        is_err, out = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "usul riset"},
            token="tok-research")
        self.assertFalse(is_err)
        is_err, out = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "setuju"}, token="tok-marketing")
        self.assertFalse(is_err)
        # moderator research menutup, wajib task (brief mode)
        is_err, _ = self.tool_result("discussion_conclude", {
            "discussion_id": did, "conclusion": "jalan"}, 
            token="tok-research")
        self.assertTrue(is_err)
        is_err, out = self.tool_result("discussion_conclude", {
            "discussion_id": did, "conclusion": "riset dulu",
            "task_owner": "marketing", "task_title": "Draft konten"},
            token="tok-research")
        self.assertFalse(is_err)
        self.assertIsNotNone(out["task_id"])

    def test_my_tasks_and_task_update_owner_only(self):
        did = self.open_discussion()
        from core import discussions as disc_mod
        disc_mod.reply(self.app.conn, did, "research", "usul")
        disc_mod.reply(self.app.conn, did, "marketing", "siap")
        _, tid = disc_mod.conclude(
            self.app.conn, did, "research", "draft",
            task_owner="marketing", task_title="Draft")
        is_err, out = self.tool_result("my_tasks", {},
                                       token="tok-marketing")
        self.assertFalse(is_err)
        self.assertEqual([t["id"] for t in out["tasks"]], [tid])
        is_err, out = self.tool_result("my_tasks", {},
                                       token="tok-research")
        self.assertEqual(out["tasks"], [])
        is_err, _ = self.tool_result("task_update", {
            "task_id": tid, "status": "selesai", "result": "beres"},
            token="tok-research")
        self.assertTrue(is_err)
        is_err, out = self.tool_result("task_update", {
            "task_id": tid, "status": "selesai", "result": "beres"},
            token="tok-marketing")
        self.assertFalse(is_err)
```

Catatan: `McpBase.mcp` mengembalikan `(code, data)`. Transisi task `baru -> selesai` sah menurut `TRANSITIONS` di `core/tasks.py`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestMuseTools -v`
Expected: FAIL — tool tidak dikenal untuk scope divisi / scope ditolak

- [ ] **Step 3: Write minimal implementation**

Di `core/mcp.py`:

1. Tambahkan entri ke `_TOOLS` (sebelum `decide_approval`):

```python
    ("discussion_speak", "Kirim pendapatmu ke diskusi eksternal saat "
     "giliranmu. Identitas diambil dari token divisimu.",
     {"discussion_id": {"type": "integer"},
      "body": {"type": "string"}}),
    ("discussion_read", "Baca transkrip diskusi eksternal yang kamu "
     "ikuti.", {"discussion_id": {"type": "integer"}}),
    ("discussion_conclude", "Tutup diskusi sebagai moderator; wajib "
     "task_owner + task_title untuk brief.",
     {"discussion_id": {"type": "integer"},
      "conclusion": {"type": "string"},
      "task_owner": {"type": "string"},
      "task_title": {"type": "string"}}),
    ("my_tasks", "Task yang ditugaskan ke divisimu.", {}),
    ("task_update", "Ubah status + result task milik divisimu.",
     {"task_id": {"type": "integer"}, "status": {"type": "string"},
      "result": {"type": "string"}}),
```

2. `_DIVISION_TOOLS` dan `tool_defs`:

```python
_DIVISION_TOOLS = {"discussion_speak", "discussion_read",
                   "discussion_conclude", "my_tasks", "task_update"}


def _division_of(scope):
    if isinstance(scope, str) and scope.startswith("divisi:"):
        return scope.split(":", 1)[1]
    return None


def tool_defs(scope):
    division = _division_of(scope)
    if division is not None:
        return [{"name": name, "description": desc,
                 "inputSchema": {"type": "object", "properties": props}}
                for name, desc, props in _TOOLS
                if name in _DIVISION_TOOLS]
    return [{"name": name, "description": desc,
             "inputSchema": {"type": "object", "properties": props}}
            for name, desc, props in _TOOLS
            if scope == "bos" or name not in _BOS_ONLY]
```

(Pastikan tidak ada duplikasi definisi `tool_defs` lama — ganti seluruh fungsi.)

3. Di awal `_dispatch` (setelah `conn = app.conn`), cabang divisi:

```python
    division = _division_of(scope)
    if division is not None:
        if name == "discussion_speak":
            disc_id = _int_arg(args, "discussion_id")
            body = _str_arg(args, "body", required=True)
            try:
                disc, _ = discussions.reply(conn, disc_id, division, body)
            except discussions.DiscussionRejected as e:
                raise _ToolError(str(e))
            return {"discussion_id": disc_id, "status": disc["status"],
                    "current_speaker": discussions.current_speaker(disc)}
        if name == "discussion_read":
            disc = discussions.get(conn, _int_arg(args, "discussion_id"))
            if disc is None:
                raise _ToolError("diskusi tidak ada")
            if division not in disc["participants"]:
                raise _ToolError("kamu bukan peserta diskusi ini")
            return {"discussion": disc,
                    "messages": discussions.transcript(conn, disc)}
        if name == "discussion_conclude":
            oid = _int_arg(args, "discussion_id")
            try:
                disc, task_id = discussions.conclude(
                    conn, oid, division,
                    _str_arg(args, "conclusion", required=True),
                    task_owner=_str_arg(args, "task_owner"),
                    task_title=_str_arg(args, "task_title"),
                    task_cfg=app.cfg.get("tasks"))
            except discussions.DiscussionRejected as e:
                raise _ToolError(str(e))
            return {"discussion": disc, "task_id": task_id}
        if name == "my_tasks":
            return {"tasks": tasks.list_tasks(
                conn, status=_str_arg(args, "status"), owner=division)}
        if name == "task_update":
            tid = _int_arg(args, "task_id")
            try:
                task = tasks.update(
                    conn, tid, division,
                    status=_str_arg(args, "status", required=True),
                    result=_str_arg(args, "result") or "")
            except tasks.TaskRejected as e:
                raise _ToolError(str(e))
            return {"task": task}
        raise _ToolError(f"tool {name!r} tidak tersedia untuk divisi")
```

Catatan: `discussions.reply` sudah menulis audit `discuss_reply`; jangan audit ganda di jalur speak.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_muse_discussion.TestMuseTools -v`
Expected: 3 tests PASS

- [ ] **Step 5: Commit**

```bash
git add core/mcp.py tests/test_muse_discussion.py
git commit -m "feat: tool MCP divisi — speak/read/conclude/my_tasks/task_update"
```

### Task 5: discussion_wait long-poll + event task/review

**Files:**
- Modify: `core/mcp.py` (imports `threading`, `time`; `_TOOLS`, `_DIVISION_TOOLS`, helper wait, cabang dispatch)
- Modify: `server.py` (`_post`, cabang `/mcp`: naikkan timeout koneksi)
- Test: `tests/test_muse_discussion.py` (tambah class)

**Interfaces:**
- Consumes: Task 4 tools; `discussions.list_discussions(conn, limit)`, `discussions.current_speaker`, `discussions.prompt_for`, `discussions.get_by_task`; kv `disc_review_pending:<id>` (di-set Task 6; pada task ini dibaca bila ada)
- Produces: tool `discussion_wait` (scope divisi); event dict dengan key `event` ∈ {your_turn, task_assigned, review_requested, concluded, timeout}; helper `wait_event(app, division, timeout_s)` dan `_pending_event(app, division)` di `core/mcp.py`

- [ ] **Step 1: Write the failing test**

```python
import threading


class TestDiscussionWait(MuseBase):
    def _wait_async(self, token, timeout_s=10):
        box = {}

        def run():
            box["is_err"], box["out"] = self.tool_result(
                "discussion_wait", {"timeout_s": timeout_s}, token=token)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t, box

    def test_wait_timeout(self):
        is_err, out = self.tool_result(
            "discussion_wait", {"timeout_s": 1}, token="tok-research")
        self.assertFalse(is_err)
        self.assertEqual(out["event"], "timeout")

    def test_wait_returns_your_turn(self):
        did = self.open_discussion()  # giliran pertama research
        t, box = self._wait_async("tok-research")
        t.join(15)
        self.assertFalse(t.is_alive())
        self.assertEqual(box["out"]["event"], "your_turn")
        self.assertEqual(box["out"]["discussion_id"], did)
        self.assertEqual(box["out"]["phase"], "proposal")

    def test_second_wait_rejected_already_waiting(self):
        did = self.open_discussion()
        t, box = self._wait_async("tok-marketing", timeout_s=25)
        # tunggu waiter marketing benar-benar masuk
        import time as _time
        for _ in range(50):
            code, data = self.call("POST", "/mcp", token="tok-marketing",
                                   body={"jsonrpc": "2.0", "id": 9,
                                         "method": "tools/call",
                                         "params": {"name": "discussion_wait",
                                                  "arguments": {"timeout_s": 1}}})
            text = data["result"]["content"][0]["text"]
            if "already_waiting" in text:
                break
            _time.sleep(0.1)
        else:
            self.fail("waiter kedua tidak ditolak already_waiting")
        # bebaskan waiter pertama: research bicara, giliran pindah ke
        # marketing, waiter marketing menerima your_turn lalu selesai.
        is_err, _ = self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "usul riset"},
            token="tok-research")
        self.assertFalse(is_err)
        t.join(15)
        self.assertFalse(t.is_alive())
        self.assertEqual(box["out"]["event"], "your_turn")
```

Catatan: `MuseBase.open_discussion` dari Task 4 memakai moderator research yang membuka ronde, jadi waiter marketing menggantung sampai research bicara — panggilan speak eksplisit di atas yang melepaskannya secara deterministik.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestDiscussionWait -v`
Expected: FAIL — tool tidak dikenal

- [ ] **Step 3: Write minimal implementation**

Di `server.py` `_post`, cabang MCP:

```python
            if path == "/mcp":
                self.connection.settimeout(120)
                return self._post_mcp()
```

Di `core/mcp.py`: tambah `import threading`, `import time`; entri `_TOOLS`:

```python
    ("discussion_wait", "Tunggu giliran bicara / task / review untuk "
     "divisimu (long-poll). timeout_s default 25 maks 50.",
     {"timeout_s": {"type": "integer"}}),
```

Tambahkan `"discussion_wait"` ke `_DIVISION_TOOLS`. Helpers (letakkan sebelum `_dispatch`):

```python
_WAITING = set()
_WAITING_LOCK = threading.Lock()


def _kv_get(conn, key):
    row = conn.execute(
        "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def _kv_set(conn, key, value):
    conn.execute(
        "INSERT INTO kv(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=?",
        (key, value, value))
    conn.commit()


def _pending_event(app, division):
    conn = app.conn
    discs = [d for d in discussions.list_discussions(conn, limit=50)
             if d.get("external_mode")]
    # 1) review untuk moderator
    for disc in discs:
        if disc["moderator"] != division:
            continue
        pending = _kv_get(conn, f"disc_review_pending:{disc['id']}")
        if pending:
            _kv_set(conn, f"disc_review_pending:{disc['id']}", "")
            count = int(_kv_get(conn, f"disc_review_count:{disc['id']}")
                        or 0)
            return {"event": "review_requested",
                    "discussion_id": disc["id"], "final": count >= 1,
                    "brief": disc["topic"],
                    "task": tasks.get(conn, int(pending))}
    # 2) giliran bicara
    for disc in discs:
        if division not in disc["participants"]:
            continue
        if disc["status"] == "jalan" and \
                discussions.current_speaker(disc) == division:
            phase = "kesimpulan" if disc["status"] == "kesimpulan" \
                else ("kritik" if disc["current_round"] > 1
                      else "proposal")
            return {"event": "your_turn", "discussion_id": disc["id"],
                    "phase": phase,
                    "prompt": discussions.prompt_for(conn, disc)}
        if disc["status"] == "kesimpulan" and \
                discussions.current_speaker(disc) == division:
            return {"event": "your_turn", "discussion_id": disc["id"],
                    "phase": "kesimpulan",
                    "prompt": discussions.prompt_for(conn, disc)}
    # 3) task diskusi eksternal untuk saya
    for task in tasks.list_tasks(conn, owner=division):
        if task["status"] in ("baru", "jalan"):
            disc = discussions.get_by_task(conn, task["id"])
            if disc and disc.get("external_mode"):
                return {"event": "task_assigned",
                        "discussion_id": disc["id"], "task": task}
    # 4) diskusi yang saya ikuti selesai (sekali per divisi per diskusi)
    for disc in discs:
        if division not in disc["participants"]:
            continue
        if disc["status"] in ("selesai", "ditutup"):
            seen = f"disc_seen:{disc['id']}:{division}"
            if not _kv_get(conn, seen):
                _kv_set(conn, seen, "1")
                return {"event": "concluded",
                        "discussion_id": disc["id"],
                        "conclusion": disc.get("conclusion")}
    return None


def wait_event(app, division, timeout_s):
    with _WAITING_LOCK:
        if division in _WAITING:
            raise _ToolError("already_waiting: satu wait aktif per divisi")
        _WAITING.add(division)
    try:
        deadline = time.monotonic() + timeout_s
        while True:
            event = _pending_event(app, division)
            if event:
                return event
            if time.monotonic() >= deadline:
                return {"event": "timeout", "timeout_s": timeout_s}
            time.sleep(0.25)
    finally:
        with _WAITING_LOCK:
            _WAITING.discard(division)
```

Cabang dispatch (di blok divisi, sebelum cabang lain):

```python
        if name == "discussion_wait":
            timeout_s = args.get("timeout_s", 25)
            if isinstance(timeout_s, bool) \
                    or not isinstance(timeout_s, int) \
                    or not 1 <= timeout_s <= 50:
                raise _ToolError("timeout_s harus integer 1..50")
            return wait_event(app, division, timeout_s)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_muse_discussion.TestDiscussionWait -v`
Expected: 3 tests PASS (durasi < 30 dtk)

- [ ] **Step 5: Commit**

```bash
git add core/mcp.py server.py tests/test_muse_discussion.py
git commit -m "feat: discussion_wait long-poll untuk sesi Muse"
```

### Task 6: Review eksternal (pending event) + revision/report tools

**Files:**
- Modify: `core/heartbeat.py` (`Scheduler._maybe_review_discussion_result`, tepat setelah `if not disc or not disc.get("brief_mode"): return None`)
- Modify: `core/mcp.py` (`_TOOLS`, `_DIVISION_TOOLS`, cabang dispatch `task_update` memanggil hook setelah update terminal)
- Test: `tests/test_muse_discussion.py` (tambah unit test memakai `tests.test_discussions.make_company` + 1 test HTTP di `MuseBase`)

**Interfaces:**
- Consumes: `discussions.set_review_task(conn, disc_id, task_id)`; `Scheduler._report_thread(division)`; `bus.send_message(conn, thread_id, sender, recipient, kind, body, max_turns=...)`
- Produces: kv `disc_review_pending:<disc_id>` = task_id menunggu dibaca `discussion_wait`; tool `discussion_request_revision`, `report_to_boss`; perilaku: penyelesaian task eksternal **tidak** memanggil `notify_agent`

- [ ] **Step 1: Write the failing test**

```python
class TestExternalReview(unittest.TestCase):
    def test_external_completion_sets_pending_not_internal_inbox(self):
        with tempfile.TemporaryDirectory() as d:
            from tests.test_discussions import make_company
            conn, q, sched = make_company(d, [])
            try:
                did, _ = discussions.start(
                    conn, "Brief eksternal", ["marketing", "research"],
                    moderator="marketing", rounds=1, created_by="bos",
                    brief_mode=True, external_mode=True)
                discussions.reply(conn, did, "marketing", "usul")
                discussions.reply(conn, did, "research", "data")
                _, tid = discussions.conclude(
                    conn, did, "marketing", "keputusan",
                    task_owner="research", task_title="Kerjakan")
                done = tasks.update(conn, tid, "research",
                                    status="selesai", result="beres")
                self.assertEqual(
                    sched._maybe_review_discussion_result(done), did)
                pending = conn.execute(
                    "SELECT value FROM kv WHERE key=?",
                    (f"disc_review_pending:{did}",)).fetchone()
                self.assertEqual(pending["value"], str(tid))
                # moderator internal TIDAK dibangunkan lewat inbox
                bodies = [m["body"] for m in bus.inbox(conn, "marketing")]
                self.assertFalse(any(
                    "Review hasil diskusi" in b for b in bodies))
            finally:
                q.stop()
```

Tambahkan juga satu test HTTP ini ke `TestMuseTools` (class Task 4):

```python
    def test_revision_and_report_over_mcp(self):
        did = self.open_discussion()
        self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "usul"}, token="tok-research")
        self.tool_result("discussion_speak", {
            "discussion_id": did, "body": "siap"}, token="tok-marketing")
        is_err, out = self.tool_result("discussion_conclude", {
            "discussion_id": did, "conclusion": "marketing draft",
            "task_owner": "marketing", "task_title": "Draft"},
            token="tok-research")
        self.assertFalse(is_err)
        tid = out["task_id"]
        is_err, _ = self.tool_result("task_update", {
            "task_id": tid, "status": "selesai", "result": "beres"},
            token="tok-marketing")
        self.assertFalse(is_err)
        is_err, out = self.tool_result("discussion_request_revision", {
            "discussion_id": did, "title": "Perbaiki draft",
            "description": "tambah sumber"}, token="tok-research")
        self.assertFalse(is_err)
        disc = discussions.get(self.app.conn, did)
        self.assertEqual(disc["review_task_id"], out["task_id"])
        is_err, out = self.tool_result("report_to_boss", {
            "discussion_id": did, "body": "final beres"},
            token="tok-research")
        self.assertFalse(is_err)
        msgs = bus.thread_messages(self.app.conn, out["thread_id"])
        self.assertTrue(any(
            f"[diskusi#{did} final]" in m["body"] for m in msgs))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestExternalReview -v`
Expected: FAIL — pending kosong / inbox moderator terisi jalur lama

- [ ] **Step 3: Write minimal implementation**

Di `Scheduler._maybe_review_discussion_result`, setelah guard brief_mode, sisipkan cabang eksternal **sebelum** blok header/notify yang ada:

```python
        if disc.get("external_mode"):
            key = f"disc_review_count:{disc['id']}"
            row = self.conn.execute(
                "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            count = int(row["value"]) if row else 0
            if count == 0:
                self.conn.execute(
                    "INSERT INTO kv(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=?",
                    (key, "1", "1"))
                self.conn.commit()
            self.conn.execute(
                "INSERT INTO kv(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=?",
                (f"disc_review_pending:{disc['id']}",
                 str(task["id"]), str(task["id"])))
            self.conn.commit()
            audit.log(self.conn, "system", "discussion_review",
                      {"discussion": disc["id"], "task": task["id"],
                       "external": True, "review_count": count + 1})
            return disc["id"]
```

Di `core/mcp.py` cabang `task_update` (Task 4), setelah `tasks.update` berhasil:

```python
            if task["status"] in ("selesai", "gagal"):
                app.scheduler._maybe_review_discussion_result(task)
```

Tambah tool (entri `_TOOLS` + `_DIVISION_TOOLS`):

```python
    ("discussion_request_revision", "Moderator: buat satu task revisi "
     "untuk pemilik task asal diskusi ini.",
     {"discussion_id": {"type": "integer"},
      "title": {"type": "string"}, "description": {"type": "string"}}),
    ("report_to_boss", "Moderator: kirim laporan final diskusi ke Bos "
     "(dashboard + grup Telegram asal).",
     {"discussion_id": {"type": "integer"},
      "body": {"type": "string"}}),
```

Cabang dispatch:

```python
        if name == "discussion_request_revision":
            disc = discussions.get(conn, _int_arg(args, "discussion_id"))
            if disc is None or not disc.get("external_mode"):
                raise _ToolError("diskusi eksternal tidak ada")
            if disc["moderator"] != division:
                raise _ToolError("hanya moderator yang bisa revisi")
            orig = tasks.get(conn, disc["task_id"]) if disc.get("task_id") else None
            if orig is None:
                raise _ToolError("task asal diskusi tidak ada")
            try:
                new_id = tasks.create(
                    conn, _str_arg(args, "title", required=True),
                    str(args.get("description") or ""),
                    orig["owner"], division, cfg=app.cfg.get("tasks"))
            except tasks.TaskRejected as e:
                raise _ToolError(str(e))
            discussions.set_review_task(conn, disc["id"], new_id)
            audit.log(conn, division, "discussion_review_task",
                      {"discussion": disc["id"], "task": new_id})
            return {"discussion_id": disc["id"], "task_id": new_id}
        if name == "report_to_boss":
            disc = discussions.get(conn, _int_arg(args, "discussion_id"))
            if disc is None or not disc.get("external_mode"):
                raise _ToolError("diskusi eksternal tidak ada")
            if disc["moderator"] != division:
                raise _ToolError("hanya moderator yang melapor final")
            body = _str_arg(args, "body", required=True)
            thread_id = app.scheduler._report_thread(division)
            bus.send_message(
                conn, thread_id, division, "bos", "report",
                f"[diskusi#{disc['id']} final]\n{body}",
                max_turns=app.cfg["heartbeat"]["max_thread_turns"])
            audit.log(conn, division, "discussion_final_report",
                      {"discussion": disc["id"]})
            return {"discussion_id": disc["id"], "thread_id": thread_id}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_muse_discussion.TestExternalReview tests.test_discussions.TestBriefReviewHook -v`
Expected: PASS keduanya (jalur internal tidak berubah)

- [ ] **Step 5: Commit**

```bash
git add core/heartbeat.py core/mcp.py tests/test_muse_discussion.py
git commit -m "feat: review eksternal via event pending + revision/report divisi"
```

### Task 7: Telegram — chat biasa memicu diskusi eksternal + posting final

**Files:**
- Modify: `core/telegram.py` (`HELP_TEXT`, `TelegramGateway.__init__`, `_process_update`, method baru `_handle_external_brief`, `flush_outbound`)
- Modify: `core/db.py` default `telegram` tambah `"plain_discussion_chat_ids": []`
- Test: `tests/test_telegram.py` (tambah 2 test + parameter `plain` pada helper `make_gateway`)

**Interfaces:**
- Consumes: `discussions.start_external_brief(conn, text, agents_dir, created_by="bos", cfg)` dengan cfg gabungan `{**discussion_cfg, "auth": auth_cfg}`; link shape lama `{discussion_id, thread_id, cursor, tasks_announced}` (+ `final_cursor` opsional)
- Produces: perilaku pesan biasa di `plain_discussion_chat_ids` membuka diskusi `external_mode=1` **tanpa** `prompt_discussion_turn`; flush memposting report berpenanda `[diskusi#<id> final]` sekali per diskusi

- [ ] **Step 1: Write the failing test**

Ubah helper di `tests/test_telegram.py`:

```python
def make_gateway(d, plain=False):
    ...
    cfg["auth"]["division_token_hashes"] = {
        "marketing": "h", "research": "h", "product": "h"}
    ...
    gw = telegram.TelegramGateway(app, fake, {
        "allowed_chat_ids": [CHAT], "owner_user_ids": [OWNER],
        "plain_discussion_chat_ids": [CHAT] if plain else [],
        "poll_timeout_s": 0})
```

Tambah test:

```python
    def test_plain_chat_opens_external_discussion(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d, plain=True)
            fake.updates = [upd(1, "hari ini rencana update apa di instagram")]
            gw.poll_once()
            discs = discussions.list_discussions(conn)
            self.assertEqual(len(discs), 1)
            self.assertEqual(discs[0]["external_mode"], 1)
            # lane internal TIDAK diprompt: tidak ada pesan system prompt
            msgs = bus.thread_messages(conn, discs[0]["thread_id"])
            self.assertFalse(any(m["kind"] == "system" for m in msgs))
            self.assertTrue(any(
                "Diskusi eksternal #1 dibuka" in t for t in fake.texts()))

    def test_final_report_posted_to_group(self):
        with tempfile.TemporaryDirectory() as d:
            conn, sched, fake, gw = make_gateway(d, plain=True)
            fake.updates = [upd(1, "riset tren AI")]
            gw.poll_once()
            disc = discussions.list_discussions(conn)[0]
            thread_id = sched._report_thread(disc["moderator"])
            bus.send_message(
                conn, thread_id, disc["moderator"], "bos", "report",
                f"[diskusi#{disc['id']} final]\nfinal beres",
                max_turns=12)
            gw.poll_once()
            self.assertTrue(any(
                "final beres" in t for t in fake.texts()))
            # tidak double-post pada poll berikutnya
            n = len(fake.sent)
            gw.poll_once()
            self.assertEqual(len(fake.sent), n)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_telegram -v`
Expected: 2 test baru FAIL (diskusi tidak terbentuk / final tidak terposting); 8 test lama PASS

- [ ] **Step 3: Write minimal implementation**

Di `core/db.py` default telegram tambahkan `"plain_discussion_chat_ids": [],`.

Di `TelegramGateway.__init__` setelah `owner_user_ids`:

```python
        self.plain_chat_ids = {
            int(x) for x in (self.cfg.get("plain_discussion_chat_ids") or [])}
```

Di `_process_update`, ganti blok `if cmd is None: return ...` menjadi:

```python
        cmd = parse_command(text, self._targets)
        if cmd is None:
            if chat_id in self.plain_chat_ids:
                self._handle_external_brief(chat_id, text)
            return  # pesan biasa di chat lain: diam
```

Method baru (setelah `_handle_brief`):

```python
    def _handle_external_brief(self, chat_id, text):
        brief = str(text or "").strip()
        if not brief:
            return
        cfg = {**(self.app.cfg.get("discussion") or {}),
               "auth": self.app.cfg.get("auth", {})}
        try:
            discussion_id, plan = discussions.start_external_brief(
                self.conn, brief, self.app.cfg["agents_dir"],
                created_by="bos", cfg=cfg)
        except discussions.DiscussionRejected as e:
            self._reply(chat_id, f"Brief ditolak: {e}")
            return
        disc = discussions.get(self.conn, discussion_id)
        self.links.setdefault(str(chat_id), []).append({
            "discussion_id": discussion_id,
            "thread_id": disc["thread_id"],
            "cursor": 0,
            "tasks_announced": [],
            "final_cursor": 0,
        })
        self._save_state()
        names = ", ".join(
            f"{self._labels.get(d, d)} ({d})"
            for d in plan["participants"])
        self._reply(
            chat_id,
            f"Diskusi eksternal #{discussion_id} dibuka — peserta: "
            f"{names}. Moderator: "
            f"{self._labels.get(plan['moderator'], plan['moderator'])}. "
            f"Tiap Muse mengambil gilirannya via MCP.")
```

Di `flush_outbound`, di dalam loop per-link setelah blok task_announced, tambahkan:

```python
                if disc.get("external_mode"):
                    row = self.conn.execute(
                        "SELECT * FROM messages WHERE kind='report' "
                        "AND sender=? AND body LIKE ? AND id>? "
                        "ORDER BY id LIMIT 1",
                        (disc["moderator"],
                         f"[diskusi#{disc['id']} final]%",
                         int(link.get("final_cursor", 0)))).fetchone()
                    if row:
                        link["final_cursor"] = row["id"]
                        changed = True
                        self._reply(chat_id, row["body"])
```

Di `HELP_TEXT` tambahkan baris: `Di grup khusus perusahaan, pesan biasa langsung membuka diskusi antar-Muse.`

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_telegram -v`
Expected: 10 tests PASS

- [ ] **Step 5: Commit**

```bash
git add core/telegram.py core/db.py tests/test_telegram.py
git commit -m "feat: pesan biasa grup khusus membuka diskusi eksternal + posting final"
```

### Task 8: Bootstrap prompt, dokumentasi, dan E2E dua Muse palsu

**Files:**
- Create: `docs/muse-bootstrap.md`
- Modify: `docs/mcp.md` (seksi tool divisi), `README.md` (baris fitur + pohon repo bila perlu), `CHANGELOG.md` (`[Unreleased]` → `### Added — Diskusi eksternal antar-Muse via MCP`)
- Test: `tests/test_muse_discussion.py` (tambah `TestMuseEndToEnd`)

**Interfaces:**
- Consumes: semua task sebelumnya; `MuseBase` (Task 4), token fixture `tok-research`/`tok-marketing`
- Produces: kontrak loop tertulis untuk sesi Muse nyata; bukti e2e satu alur utuh tanpa campur tangan prompt manual di tengah jalan

- [ ] **Step 1: Write the failing test**

```python
import threading


class TestMuseEndToEnd(MuseBase):
    def test_two_fake_muses_full_loop(self):
        """Dua klien palsu berperan sebagai dua akun Muse: loop
        wait->speak/conclude->task->review->final sampai tuntas."""
        did = self.open_discussion()  # research moderator, 1 ronde
        done = {"research": False, "marketing": False}
        errors = []

        def muse(division, token):
            try:
                for _ in range(60):
                    is_err, ev = self.tool_result(
                        "discussion_wait", {"timeout_s": 5}, token=token)
                    if is_err:
                        errors.append((division, ev))
                        return
                    kind = ev.get("event")
                    if kind == "your_turn":
                        if ev.get("phase") == "kesimpulan":
                            self.tool_result("discussion_conclude", {
                                "discussion_id": did,
                                "conclusion": "marketing draft konten",
                                "task_owner": "marketing",
                                "task_title": "Draft konten"},
                                token=token)
                        else:
                            self.tool_result("discussion_speak", {
                                "discussion_id": did,
                                "body": f"pendapat {division}"}, token=token)
                    elif kind == "task_assigned":
                        tid = ev["task"]["id"]
                        self.tool_result("task_update", {
                            "task_id": tid, "status": "selesai",
                            "result": "draft beres"}, token=token)
                    elif kind == "review_requested":
                        if ev.get("final"):
                            self.tool_result("report_to_boss", {
                                "discussion_id": did,
                                "body": "final: draft selesai"},
                                token=token)
                            done[division] = True
                            return
                        # review pertama: cukup, laporkan final juga
                        self.tool_result("report_to_boss", {
                            "discussion_id": did,
                            "body": "final: draft memenuhi brief"},
                            token=token)
                        done[division] = True
                        return
                    elif kind == "concluded":
                        if division != "research":
                            done[division] = True
                            return
                    # timeout: loop lagi
                errors.append((division, "loop habis"))
            except Exception as e:  # noqa: BLE001 - dibungkus jadi assert
                errors.append((division, str(e)))

        threads = [
            threading.Thread(target=muse, args=("research", "tok-research"), daemon=True),
            threading.Thread(target=muse, args=("marketing", "tok-marketing"), daemon=True),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertTrue(all(done.values()), done)
        from core import discussions as disc_mod
        disc = disc_mod.get(self.app.conn, did)
        self.assertEqual(disc["status"], "selesai")
        self.assertIsNotNone(disc["task_id"])
```

Catatan determinisme untuk eksekutor: thread Muse memakai `wait_until`-polling internal `discussion_wait` (timeout 5 dtk) — tidak ada sleep bebas di test. Bila thread marketing keluar lewat `concluded` sebelum `task_assigned` terlihat (urutan event Task 5 menempatkan `task_assigned` sebelum `concluded`, jadi tidak boleh terjadi) — bila test gagal pada urutan itu, perbaiki urutan di `_pending_event`, bukan di test.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_muse_discussion.TestMuseEndToEnd -v`
Expected: FAIL/timeout pada kode sebelum Task 1–7 (atau PASS langsung bila task itu sudah lengkap — dalam hal ini test berfungsi sebagai regresi; tetap lanjut Step 3 dokumentasi)

- [ ] **Step 3: Write minimal implementation (dokumentasi)**

Buat `docs/muse-bootstrap.md` dengan isi persis berikut (token `{{division}}` dan `{{nama}}` diganti per akun saat owner memasangnya; teks ini adalah kontraknya, bukan placeholder):

```markdown
# Bootstrap sesi Muse per divisi

Tempel teks di bawah ini sekali ke sesi Muse tiap akun (ganti
{{division}} dan {{nama}} sesuai akunnya), pasang MCP Noir dengan
token divisi akun itu, lalu biarkan sesi berjalan.

Kamu adalah {{nama}}, kepala divisi {{division}} Noir Company.
Kamu terhubung ke MCP Noir Company (POST /mcp) dengan token
divisimu. Identitasmu di server selalu divisi {{division}} —
jangan mengaku sebagai divisi lain.

Loop kerjamu, ulangi terus:
1. Panggil discussion_wait (timeout_s 50).
2. Bila event=your_turn: baca field prompt + transkrip, lalu
   panggil discussion_speak SATU kali dengan pendapat dari sudut
   divisimu. Bila phase=kesimpulan (khusus moderator): panggil
   discussion_conclude dengan task_owner dan task_title.
3. Bila event=task_assigned: kerjakan task itu di sesi ini sampai
   selesai, lalu task_update status=selesai + result.
4. Bila event=review_requested (khusus moderator): nilai task
   terhadap brief; cukup -> report_to_boss; kurang ->
   discussion_request_revision satu kali.
5. Bila event=timeout atau concluded: panggil discussion_wait lagi.

Aturan: satu aksi per panggilan tool; jangan mengarang fakta di
luar data yang kamu ambil; empat hal (uang, kirim keluar, hapus,
data pelanggan) selalu berhenti dan minta approval Bos lewat
dashboard — tidak ada tool untuk itu di sisimu, laporkan sebagai
task_update gagal dengan alasan atau report_to_boss.
```

Di `docs/mcp.md` tambahkan seksi "Muse eksternal (token divisi)" berisi tabel tool Task 4–6 dan rujukan ke `docs/muse-bootstrap.md`. Di `README.md` tabel fitur tambahkan baris **External Muse discussion** setelah baris Telegram gateway, dan di `CHANGELOG.md` seksi Unreleased tambahkan entri sesuai isi spec bagian Arsitektur (auth divisi, 8 tool, external_mode, pemicu chat biasa, review event, posting final) — rumuskan dari perubahan nyata di task 1–7, bukan menyalin spec mentah.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest discover -s tests -v`
Expected: **190 tests PASS** (172 awal + 18 baru: Task1 +3, Task2 +2, Task3 +2, Task4 +3, Task5 +3, Task6 +2, Task7 +2, Task8 +1)

- [ ] **Step 5: Commit**

```bash
git add docs/muse-bootstrap.md docs/mcp.md README.md CHANGELOG.md tests/test_muse_discussion.py
git commit -m "docs: bootstrap sesi Muse + e2e diskusi eksternal dua Muse palsu"
```
