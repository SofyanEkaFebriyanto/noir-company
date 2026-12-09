"""Digest pagi ke Bos: ringkasan 24 jam perusahaan, sekali sehari
setelah 07:05 WIB (sesudah reset budget 07:00)."""
from datetime import datetime, timedelta, timezone

from core import approvals, audit, bus, tasks

WIB = timezone(timedelta(hours=7), "WIB")


def build(conn, cfg, now=None):
    now = now or datetime.now(timezone.utc)
    since = (now.astimezone(timezone.utc)
             - timedelta(hours=24)).isoformat()
    done = [t for t in tasks.list_tasks(conn, status="selesai",
                                        limit=100)
            if t["updated_at"] >= since]
    failed = [t for t in tasks.list_tasks(conn, status="gagal",
                                          limit=100)
              if t["updated_at"] >= since]
    open_tasks = [dict(r) for r in conn.execute(
        "SELECT * FROM tasks WHERE status IN "
        "('baru','jalan','menunggu_approval') ORDER BY id").fetchall()]
    pending = approvals.list_pending(conn)
    errors = [r for r in audit.recent(conn, 200)
              if r["action"] in ("llm_error", "wake_lane_error",
                                 "wake_error") and r["ts"] >= since]
    lines = [f"Digest Noir Company "
             f"{now.astimezone(WIB).strftime('%d %b %Y %H:%M WIB')}", ""]
    lines.append(f"Task selesai 24 jam: {len(done)}")
    for t in done[:10]:
        lines.append(f"- #{t['id']} {t['title']} ({t['owner']})")
    if failed:
        lines.append(f"Task gagal 24 jam: {len(failed)}")
        for t in failed[:5]:
            lines.append(f"- #{t['id']} {t['title']} ({t['owner']})")
    lines.append(f"Task terbuka: {len(open_tasks)}")
    by_owner = {}
    for t in open_tasks:
        by_owner[t["owner"]] = by_owner.get(t["owner"], 0) + 1
    for owner in sorted(by_owner):
        lines.append(f"- {owner}: {by_owner[owner]}")
    lines.append(f"Approval menunggu Bos: {len(pending)}")
    for a in pending:
        lines.append(f"- #{a['id']} [{a['kind']}] {a['title']} "
                     f"dari {a['agent']}")
    yesterday = (now.astimezone(WIB) - timedelta(days=1)).strftime(
        "%Y-%m-%d")
    spent = conn.execute(
        "SELECT agent_id, llm_calls FROM budget WHERE day=? "
        "AND llm_calls > 0 ORDER BY llm_calls DESC",
        (yesterday,)).fetchall()
    if spent:
        lines.append("Budget LLM kemarin: " + ", ".join(
            f"{r['agent_id']} {r['llm_calls']}" for r in spent))
    if errors:
        lines.append(f"Error lane/agent 24 jam: {len(errors)} "
                     f"(detail di audit)")
    return "\n".join(lines)


def maybe_send(scheduler, now=None):
    """Kirim digest bila sudah lewat jam digest dan belum hari ini."""
    cfg = scheduler.cfg.get("digest", {})
    moment = (now or datetime.now(timezone.utc)).astimezone(WIB)
    hour = cfg.get("hour_wib", 7)
    minute = cfg.get("minute_wib", 5)
    if (moment.hour, moment.minute) < (hour, minute):
        return False
    day = moment.strftime("%Y-%m-%d")
    conn = scheduler.conn
    row = conn.execute(
        "SELECT value FROM kv WHERE key='last_digest_day'").fetchone()
    if row and row["value"] == day:
        return False
    text = build(conn, scheduler.cfg, now=moment)
    thread_id = bus.create_thread(
        conn, "system", f"Digest pagi {day}", [])
    bus.send_message(conn, thread_id, "system", "bos", "report", text)
    conn.execute(
        "INSERT INTO kv(key,value) VALUES('last_digest_day',?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (day,))
    conn.commit()
    audit.log(conn, "system", "digest_sent", {"day": day,
                                               "thread": thread_id})
    return True
