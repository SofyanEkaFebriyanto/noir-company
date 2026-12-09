"""Bus pesan antar agent: thread, inbox, maks giliran anti-loop."""
from datetime import datetime, timezone

from core import audit

# Pengirim yang pesannya tidak memotong giliran thread.
FREE_SENDERS = {"bos", "manajer", "system"}


class ThreadClosed(Exception):
    """Thread tertutup atau maks giliran habis."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def create_thread(conn, created_by, title, participants):
    cur = conn.execute(
        "INSERT INTO threads(title, created_by, created_at) VALUES(?,?,?)",
        (title, created_by, _now()))
    thread_id = cur.lastrowid
    for agent_id in dict.fromkeys(participants):
        conn.execute(
            "INSERT OR IGNORE INTO thread_participants(thread_id, agent_id) "
            "VALUES(?,?)", (thread_id, agent_id))
    conn.commit()
    audit.log(conn, created_by, "create_thread",
              {"thread": thread_id, "title": title,
               "participants": list(participants)})
    return thread_id


def send_message(conn, thread_id, sender, recipient, kind, body,
                 max_turns=12):
    """Kirim pesan. Melempar ThreadClosed bila thread tertutup/giliran habis.

    Cek dan naikkan turn_count dalam satu transaksi IMMEDIATE supaya dua
    agent yang membalas bersamaan tidak meloloskan pesan melewati cap.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT status, turn_count FROM threads WHERE id=?",
            (thread_id,)).fetchone()
        if row is None:
            raise ThreadClosed(f"thread {thread_id} tidak ada")
        if row["status"] != "open":
            raise ThreadClosed(f"thread {thread_id} tertutup")
        counts = kind == "chat" and sender not in FREE_SENDERS
        if counts and row["turn_count"] >= max_turns:
            conn.execute(
                "UPDATE threads SET status='closed', closed_at=? WHERE id=?",
                (_now(), thread_id))
            conn.commit()
            raise ThreadClosed(
                f"thread {thread_id} mencapai maks {max_turns} giliran")
        cur = conn.execute(
            "INSERT INTO messages(thread_id, sender, recipient, kind, body,"
            " created_at) VALUES(?,?,?,?,?,?)",
            (thread_id, sender, recipient, kind, body, _now()))
        message_id = cur.lastrowid
        if counts:
            conn.execute(
                "UPDATE threads SET turn_count=turn_count+1 WHERE id=?",
                (thread_id,))
        for agent_id in (sender, recipient):
            if agent_id not in FREE_SENDERS:
                conn.execute(
                    "INSERT OR IGNORE INTO thread_participants"
                    "(thread_id, agent_id) VALUES(?,?)",
                    (thread_id, agent_id))
        conn.commit()
    except ThreadClosed:
        raise
    except Exception:
        conn.rollback()
        raise
    audit.log(conn, sender, "send_message",
              {"thread": thread_id, "to": recipient, "kind": kind,
               "message": message_id})
    return message_id


def inbox(conn, agent_id):
    """Pesan belum dibaca untuk agent, lama dulu."""
    rows = conn.execute(
        "SELECT m.*, t.title AS thread_title FROM messages m "
        "JOIN threads t ON t.id=m.thread_id "
        "WHERE m.recipient=? AND m.read_at IS NULL ORDER BY m.id",
        (agent_id,)).fetchall()
    return [dict(r) for r in rows]


def mark_read(conn, agent_id, message_ids):
    if not message_ids:
        return
    marks = ",".join("?" * len(message_ids))
    conn.execute(
        f"UPDATE messages SET read_at=? WHERE recipient=? "
        f"AND id IN ({marks})", (_now(), agent_id, *message_ids))
    conn.commit()


def thread_messages(conn, thread_id):
    rows = conn.execute(
        "SELECT * FROM messages WHERE thread_id=? ORDER BY id",
        (thread_id,)).fetchall()
    return [dict(r) for r in rows]


def thread_participants(conn, thread_id):
    rows = conn.execute(
        "SELECT agent_id FROM thread_participants WHERE thread_id=? "
        "ORDER BY agent_id", (thread_id,)).fetchall()
    return [r["agent_id"] for r in rows]


def list_threads(conn, limit=50):
    rows = conn.execute(
        "SELECT t.*, (SELECT body FROM messages WHERE thread_id=t.id "
        "ORDER BY id DESC LIMIT 1) AS last_body, "
        "(SELECT sender FROM messages WHERE thread_id=t.id "
        "ORDER BY id DESC LIMIT 1) AS last_sender, "
        "(SELECT COUNT(*) FROM messages WHERE thread_id=t.id) "
        "AS message_count FROM threads t ORDER BY t.id DESC LIMIT ?",
        (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["participants"] = thread_participants(conn, d["id"])
        out.append(d)
    return out
