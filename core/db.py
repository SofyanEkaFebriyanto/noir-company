"""Koneksi SQLite, skema, dan config Noir Company."""
import copy
import json
import os
import sqlite3
import threading

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents(
  id TEXT PRIMARY KEY, division TEXT UNIQUE, name TEXT,
  status TEXT DEFAULT 'sleeping', created_at TEXT);
CREATE TABLE IF NOT EXISTS threads(
  id INTEGER PRIMARY KEY, title TEXT, created_by TEXT,
  status TEXT DEFAULT 'open', turn_count INTEGER DEFAULT 0,
  created_at TEXT, closed_at TEXT);
CREATE TABLE IF NOT EXISTS thread_participants(
  thread_id INTEGER, agent_id TEXT,
  PRIMARY KEY(thread_id, agent_id));
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, thread_id INTEGER, sender TEXT,
  recipient TEXT, kind TEXT, body TEXT, created_at TEXT, read_at TEXT);
CREATE TABLE IF NOT EXISTS budget(
  agent_id TEXT, day TEXT, llm_calls INTEGER DEFAULT 0,
  messages_sent INTEGER DEFAULT 0, top_up INTEGER DEFAULT 0,
  PRIMARY KEY(agent_id, day));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, ts TEXT, actor TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS idx_messages_recipient
  ON messages(recipient, read_at);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
CREATE INDEX IF NOT EXISTS idx_audit_id ON audit(id DESC);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY, title TEXT, description TEXT,
  owner TEXT, created_by TEXT, status TEXT DEFAULT 'baru',
  priority TEXT DEFAULT 'normal', parent_id INTEGER,
  depth INTEGER DEFAULT 0, result TEXT,
  created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS idx_tasks_owner_status
  ON tasks(owner, status);
CREATE INDEX IF NOT EXISTS idx_tasks_parent ON tasks(parent_id);
CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY, kind TEXT, title TEXT, detail TEXT,
  recommendation TEXT, agent TEXT, task_id INTEGER,
  status TEXT DEFAULT 'pending', created_at TEXT, expires_at TEXT,
  decided_by TEXT, decided_at TEXT, decision_note TEXT,
  command_fingerprint TEXT, consumed_at TEXT);
CREATE INDEX IF NOT EXISTS idx_approvals_status
  ON approvals(status, id);
CREATE TABLE IF NOT EXISTS goals(
  id INTEGER PRIMARY KEY, title TEXT, detail TEXT,
  status TEXT DEFAULT 'aktif', created_by TEXT,
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS discussions(
  id INTEGER PRIMARY KEY, thread_id INTEGER, topic TEXT,
  moderator TEXT, participants TEXT, rounds INTEGER,
  current_round INTEGER DEFAULT 1, turn_index INTEGER DEFAULT 0,
  status TEXT DEFAULT 'jalan', conclusion TEXT, task_id INTEGER,
  brief_mode INTEGER DEFAULT 0, review_task_id INTEGER,
  external_mode INTEGER DEFAULT 0,
  created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS idx_discussions_status
  ON discussions(status, id);
"""

DEFAULT_CONFIG = {
    "port": 8096,
    "host": "127.0.0.1",
    "db_path": "data/noir-company.db",
    "agents_dir": "agents",
    "policy_path": "POLICY.md",
    "lane": {
        "url": "mock://",
        "model": "mock",
        "api_key_env": "",
        "fallback_urls": [],
        "mock_replies": [],
    },
    "budget": {
        "llm_calls_per_agent_day": 120,
        "messages_per_agent_day": 90,
        "global_llm_calls_day": 1500,
        "reset_hour_wib": 7,
    },
    "heartbeat": {
        "routine_hours": 2,
        "quiet_hours": 6,
        "max_steps_per_wake": 8,
        "max_task_continuations": 3,
        "max_thread_turns": 12,
    },
    "auth": {
        "bos_token_hash": "",
        "manager_token_hash": "",
        "division_token_hashes": {},
        "rate_limit_per_minute": 120,
    },
    "lanes": {},
    "tasks": {"max_depth": 3, "max_children": 5, "max_open_per_owner": 10},
    "discussion": {"max_participants": 6, "max_rounds": 3,
                   "default_rounds": 2, "max_open": 3},
    "tools": {"read_roots": ["work", "agents"],
              "write_roots": ["work"], "fetch_enabled": True},
    "approvals": {"expiry_hours": 24},
    "digest": {"hour_wib": 7, "minute_wib": 5},
    "exec": {"enabled": True, "timeout_s": 60,
             "allowlist": ["python3", "node", "git", "ls", "cat",
                           "head", "tail", "wc", "grep", "find"]},
    "project_roots": [],
    "telegram": {"enabled": False,
                 "bot_token_env": "NC_TELEGRAM_BOT_TOKEN",
                 "allowed_chat_ids": [], "owner_user_ids": [],
                 "plain_discussion_chat_ids": [],
                 "poll_timeout_s": 25},
    "deny_paths": [
        "*credentials*", "*.env*", "*secret*", "*token*",
        "~/.ssh/", "config.local.json",
    ],
}


class _CursorProxy:
    """Kursor yang memegang lock koneksi saat fetch."""

    def __init__(self, cursor, lock):
        self._cursor = cursor
        self._lock = lock

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    def fetchone(self):
        with self._lock:
            return self._cursor.fetchone()

    def fetchall(self):
        with self._lock:
            return self._cursor.fetchall()

    def __iter__(self):
        with self._lock:
            return iter(self._cursor.fetchall())


class LockedConnection:
    """Satu koneksi SQLite dipakai banyak thread dengan serialisasi penuh.

    execute/commit/rollback diserialisasi RLock. Transaksi eksplisit
    (BEGIN ...) memegang lock sampai commit/rollback, jadi transaksi
    antar thread tidak saling menyela atau saling membatalkan.
    """

    def __init__(self, conn):
        self._conn = conn
        self._lock = threading.RLock()
        self._tx_owner = None

    def execute(self, sql, params=()):
        stripped = sql.strip().upper()
        if stripped.startswith("BEGIN"):
            self._lock.acquire()
            self._tx_owner = threading.get_ident()
            try:
                return _CursorProxy(self._conn.execute(sql, params),
                                    self._lock)
            except Exception:
                self._tx_owner = None
                self._lock.release()
                raise
        with self._lock:
            return _CursorProxy(self._conn.execute(sql, params), self._lock)

    def executescript(self, script):
        with self._lock:
            return self._conn.executescript(script)

    def commit(self):
        if self._tx_owner == threading.get_ident():
            try:
                self._conn.commit()
            finally:
                self._tx_owner = None
                self._lock.release()
        else:
            with self._lock:
                self._conn.commit()

    def rollback(self):
        if self._tx_owner == threading.get_ident():
            try:
                self._conn.rollback()
            finally:
                self._tx_owner = None
                self._lock.release()
        else:
            with self._lock:
                self._conn.rollback()


def connect(path):
    """Buka koneksi SQLite: WAL, foreign_keys, row dict-like, terserialisasi."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None  # transaksi eksplisit; autocommit selain itu
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return LockedConnection(conn)


def init_schema(conn):
    """Buat skema bila belum ada. Idempoten. Mengembalikan versi skema."""
    conn.executescript(SCHEMA)
    # migrasi kolom Fase 2 untuk DB Fase 0/1 yang sudah hidup
    cols = {r["name"] for r in conn.execute(
        "PRAGMA table_info(approvals)").fetchall()}
    for col in ("command_fingerprint", "consumed_at"):
        if col not in cols:
            conn.execute(
                f"ALTER TABLE approvals ADD COLUMN {col} TEXT")
    # migrasi kolom brief perusahaan untuk DB diskusi yang sudah hidup
    dcols = {r["name"] for r in conn.execute(
        "PRAGMA table_info(discussions)").fetchall()}
    if "brief_mode" not in dcols:
        conn.execute(
            "ALTER TABLE discussions ADD COLUMN brief_mode "
            "INTEGER DEFAULT 0")
    if "review_task_id" not in dcols:
        conn.execute(
            "ALTER TABLE discussions ADD COLUMN review_task_id INTEGER")
    if "external_mode" not in dcols:
        conn.execute(
            "ALTER TABLE discussions ADD COLUMN external_mode "
            "INTEGER DEFAULT 0")
    conn.execute(
        "INSERT INTO kv(key, value) VALUES('schema_version', ?) "
        "ON CONFLICT(key) DO NOTHING", (str(SCHEMA_VERSION),))
    conn.commit()
    row = conn.execute(
        "SELECT value FROM kv WHERE key='schema_version'").fetchone()
    return int(row[0])


def load_config(path):
    """Baca config JSON, merge di atas default per seksi.

    File tidak ada = default murni. `config.local.json` di sebelah file
    config (bila ada) menimpa lagi, untuk rahasia produksi yang tidak
    di-commit.
    """
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    for candidate in (path, _local_variant(path)):
        if candidate and os.path.exists(candidate):
            with open(candidate, encoding="utf-8") as f:
                _merge(cfg, json.load(f))
    return cfg


def _local_variant(path):
    if not path:
        return None
    directory, name = os.path.split(path)
    if name == "config.local.json":
        return None
    return os.path.join(directory, "config.local.json")


def _merge(base, override):
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base
