"""Task board + delegasi antar kepala divisi dengan anti-loop.

Batas keras: kedalaman rantai delegasi, anak per induk, task terbuka
per pemilik. Status terminal (selesai/gagal) tidak bisa dibuka lagi.
"""
from datetime import datetime, timezone

STATUSES = {"baru", "jalan", "menunggu_approval", "selesai", "gagal"}
ACTIVE = ("baru", "jalan", "menunggu_approval")
TRANSITIONS = {
    "baru": {"jalan", "menunggu_approval", "selesai", "gagal"},
    "jalan": {"menunggu_approval", "selesai", "gagal"},
    "menunggu_approval": {"jalan", "gagal"},
    "selesai": set(),
    "gagal": set(),
}
DEFAULT_CFG = {"max_depth": 3, "max_children": 5, "max_open_per_owner": 10}


class TaskRejected(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _row(r):
    return dict(r) if r else None


def get(conn, task_id):
    return _row(conn.execute(
        "SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def create(conn, title, description, owner, created_by, parent_id=None,
           priority="normal", cfg=None):
    cfg = {**DEFAULT_CFG, **(cfg or {})}
    if not str(title or "").strip():
        raise TaskRejected("judul task kosong")
    conn.execute("BEGIN IMMEDIATE")
    try:
        depth = 0
        if parent_id is not None:
            parent = get(conn, parent_id)
            if parent is None:
                raise TaskRejected(f"task induk {parent_id} tidak ada")
            depth = parent["depth"] + 1
            if depth > cfg["max_depth"]:
                raise TaskRejected(
                    f"rantai delegasi terlalu dalam (maks {cfg['max_depth']})")
            children = conn.execute(
                "SELECT COUNT(*) AS c FROM tasks WHERE parent_id=?",
                (parent_id,)).fetchone()["c"]
            if children >= cfg["max_children"]:
                raise TaskRejected(
                    f"task induk sudah punya {children} anak "
                    f"(maks {cfg['max_children']})")
        open_count = conn.execute(
            "SELECT COUNT(*) AS c FROM tasks WHERE owner=? AND status IN "
            "('baru','jalan','menunggu_approval')", (owner,)).fetchone()["c"]
        if open_count >= cfg["max_open_per_owner"]:
            raise TaskRejected(
                f"{owner} sudah punya {open_count} task terbuka "
                f"(maks {cfg['max_open_per_owner']})")
        cur = conn.execute(
            "INSERT INTO tasks(title, description, owner, created_by, "
            "status, priority, parent_id, depth, created_at, updated_at) "
            "VALUES(?,?,?,?, 'baru', ?, ?, ?, ?, ?)",
            (str(title)[:200], str(description or "")[:4000], owner,
             created_by, priority, parent_id, depth, _now(), _now()))
        task_id = cur.lastrowid
        conn.commit()
        return task_id
    except Exception:
        conn.rollback()
        raise


def list_tasks(conn, status=None, owner=None, limit=100):
    sql = "SELECT * FROM tasks WHERE 1=1"
    params = []
    if status:
        sql += " AND status=?"
        params.append(status)
    if owner:
        sql += " AND owner=?"
        params.append(owner)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(500, int(limit))))
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def active_for(conn, owner):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM tasks WHERE owner=? AND status IN "
        "('baru','jalan','menunggu_approval') ORDER BY id",
        (owner,)).fetchall()]


def update(conn, task_id, actor, status=None, result=None):
    conn.execute("BEGIN IMMEDIATE")
    try:
        task = get(conn, task_id)
        if task is None:
            raise TaskRejected(f"task {task_id} tidak ada")
        if actor not in (task["owner"], "bos"):
            raise TaskRejected(
                f"hanya pemilik ({task['owner']}) atau Bos yang bisa "
                f"mengubah task ini")
        if status is not None:
            if status not in STATUSES:
                raise TaskRejected(f"status {status!r} tidak dikenal")
            if status != task["status"] and \
                    status not in TRANSITIONS[task["status"]]:
                raise TaskRejected(
                    f"transisi {task['status']} -> {status} tidak sah")
        conn.execute(
            "UPDATE tasks SET status=?, result=?, updated_at=? WHERE id=?",
            (status or task["status"],
             str(result)[:4000] if result is not None
             else task["result"],
             _now(), task_id))
        conn.commit()
        return get(conn, task_id)
    except Exception:
        conn.rollback()
        raise
