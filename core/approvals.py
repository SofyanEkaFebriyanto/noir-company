"""Approval queue 4 kind terkunci: uang, kirim_keluar, hapus,
data_pelanggan. Keputusan hanya Bos (ditegakkan di API); modul ini
menegakkan status sekali putus dan kedaluwarsa 24 jam.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone

KINDS = {"uang", "kirim_keluar", "hapus", "data_pelanggan"}


class ApprovalRejected(Exception):
    pass


class ApprovalClosed(Exception):
    pass


def _now(now=None):
    return now or datetime.now(timezone.utc)


def command_fingerprint(argv, cwd):
    payload = json.dumps({"argv": [str(a) for a in argv],
                          "cwd": str(cwd)}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def create(conn, kind, title, detail, recommendation, agent,
           task_id=None, expiry_hours=24, now=None, command=None):
    if kind not in KINDS:
        raise ApprovalRejected(
            f"kind {kind!r} tidak dikenal; yang terkunci: "
            f"{', '.join(sorted(KINDS))}")
    created = _now(now)
    fingerprint = None
    if command:
        # argv persis tampil di kartu approval Bos dan tidak boleh
        # terpotong padding detail: detail agent dipotong duluan.
        if not command.get("cwd"):
            command = dict(command, cwd=f"work/{agent}")
        fingerprint = command_fingerprint(
            command.get("argv") or [], command.get("cwd"))
        detail = (str(detail or "")[:3000] + "\nPerintah: "
                  + json.dumps(command.get("argv") or [])
                  + " (cwd " + str(command.get("cwd")) + ")")
    cur = conn.execute(
        "INSERT INTO approvals(kind, title, detail, recommendation, "
        "agent, task_id, status, created_at, expires_at, "
        "command_fingerprint) "
        "VALUES(?,?,?,?,?,?, 'pending', ?, ?, ?)",
        (kind, str(title)[:200], str(detail or "")[:4000],
         str(recommendation or "")[:1000], agent, task_id,
         created.isoformat(),
         (created + timedelta(hours=expiry_hours)).isoformat(),
         fingerprint))
    conn.commit()
    return cur.lastrowid


def get(conn, approval_id):
    row = conn.execute("SELECT * FROM approvals WHERE id=?",
                       (approval_id,)).fetchone()
    return dict(row) if row else None


def list_pending(conn):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM approvals WHERE status='pending' ORDER BY id"
    ).fetchall()]


def list_recent(conn, limit=50):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM approvals ORDER BY id DESC LIMIT ?",
        (max(1, min(200, int(limit))),)).fetchall()]


def pending_for(conn, agent):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM approvals WHERE status='pending' AND agent=? "
        "ORDER BY id", (agent,)).fetchall()]


def decide(conn, approval_id, decision, decided_by, note="", now=None):
    if decision not in ("approved", "rejected"):
        raise ApprovalRejected(f"keputusan {decision!r} tidak dikenal")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = get(conn, approval_id)
        if row is None:
            raise ApprovalRejected(f"approval {approval_id} tidak ada")
        if row["status"] != "pending":
            raise ApprovalClosed(
                f"approval sudah {row['status']}, tidak bisa diubah")
        conn.execute(
            "UPDATE approvals SET status=?, decided_by=?, decided_at=?, "
            "decision_note=? WHERE id=?",
            (decision, decided_by, _now(now).isoformat(),
             str(note or "")[:500], approval_id))
        conn.commit()
        return get(conn, approval_id)
    except Exception:
        conn.rollback()
        raise


def expire_due(conn, now=None):
    moment = _now(now)
    expired = []
    conn.execute("BEGIN IMMEDIATE")
    try:
        due = [dict(r) for r in conn.execute(
            "SELECT * FROM approvals WHERE status='pending' "
            "AND expires_at < ?", (moment.isoformat(),)).fetchall()]
        for row in due:
            cur = conn.execute(
                "UPDATE approvals SET status='expired', decided_at=? "
                "WHERE id=? AND status='pending'",
                (moment.isoformat(), row["id"]))
            if cur.rowcount == 1:
                expired.append({**row, "status": "expired",
                                "decided_at": moment.isoformat()})
        conn.commit()
        return expired
    except Exception:
        conn.rollback()
        raise


def consume(conn, approval_id, agent, fingerprint, now=None):
    """Konsumsi approval perintah sekali pakai, atomik.

    Hanya approval approved milik agent itu, sidik perintah sama,
    belum pernah dikonsumsi, dan belum kedaluwarsa.
    """
    moment = _now(now)
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = get(conn, approval_id)
        if row is None:
            raise ApprovalRejected(f"approval {approval_id} tidak ada")
        if row["status"] != "approved":
            raise ApprovalRejected(
                f"approval berstatus {row['status']}, bukan approved")
        if row["agent"] != agent:
            raise ApprovalRejected("approval milik divisi lain")
        if not row.get("command_fingerprint") or \
                row["command_fingerprint"] != fingerprint:
            raise ApprovalRejected(
                "perintah tidak sama persis dengan yang disetujui")
        if row.get("consumed_at"):
            raise ApprovalRejected("approval perintah sudah dipakai")
        if row["expires_at"] < moment.isoformat():
            raise ApprovalRejected("approval sudah kedaluwarsa")
        cur = conn.execute(
            "UPDATE approvals SET consumed_at=? WHERE id=? "
            "AND consumed_at IS NULL",
            (moment.isoformat(), approval_id))
        if cur.rowcount != 1:
            raise ApprovalRejected("approval perintah sudah dipakai")
        conn.commit()
        return get(conn, approval_id)
    except Exception:
        conn.rollback()
        raise
