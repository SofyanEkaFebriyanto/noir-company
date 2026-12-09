"""Audit log append-only. Setiap aksi agent dicatat sebelum dijalankan."""
import json
from datetime import datetime, timezone


def log(conn, actor, action, detail=None):
    """Tulis satu baris audit, commit langsung. Mengembalikan id baris."""
    ts = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO audit(ts, actor, action, detail) VALUES(?,?,?,?)",
        (ts, actor, action, json.dumps(detail or {}, ensure_ascii=False)))
    conn.commit()
    return cur.lastrowid


def recent(conn, n=50):
    """Baris audit terbaru dulu, detail ter-parse dict."""
    rows = conn.execute(
        "SELECT id, ts, actor, action, detail FROM audit "
        "ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    out = []
    for r in rows:
        try:
            detail = json.loads(r["detail"] or "{}")
        except json.JSONDecodeError:
            detail = {"raw": r["detail"]}
        out.append({"id": r["id"], "ts": r["ts"], "actor": r["actor"],
                    "action": r["action"], "detail": detail})
    return out
