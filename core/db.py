"""Koneksi SQLite, skema, dan config Noir Company."""
import copy
import json
import os
import sqlite3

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
        "llm_calls_per_agent_day": 40,
        "messages_per_agent_day": 30,
        "global_llm_calls_day": 400,
        "reset_hour_wib": 7,
    },
    "heartbeat": {
        "routine_hours": 2,
        "quiet_hours": 6,
        "max_steps_per_wake": 8,
        "max_thread_turns": 12,
    },
    "auth": {
        "bos_token_hash": "",
        "manager_token_hash": "",
        "rate_limit_per_minute": 120,
    },
    "deny_paths": [
        "*credentials*", "*.env*", "*secret*", "*token*",
        "~/.ssh/", "config.local.json",
    ],
}


def connect(path):
    """Buka koneksi SQLite: WAL, foreign_keys, row dict-like, thread-safe."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_schema(conn):
    """Buat skema bila belum ada. Idempoten. Mengembalikan versi skema."""
    conn.executescript(SCHEMA)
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
