"""Mode diskusi internal antar kepala divisi.

Diskusi berjalan di atas bus yang sudah ada: satu thread per diskusi,
giliran bicara bergiliran sesuai urutan peserta, moderator menutup
dengan kesimpulan yang bisa langsung jadi task. Semua pagar lama
tetap berlaku: budget per agent, audit, kill switch, maks giliran.
Tidak ada jalur chat eksternal; transkrip tinggal di thread.
"""
import json
from datetime import datetime, timezone

from core import audit, bus, tasks

DEFAULT_CFG = {"max_participants": 6, "max_rounds": 3,
               "default_rounds": 2, "max_open": 3}
STATUSES = {"jalan", "kesimpulan", "selesai", "ditutup"}


class DiscussionRejected(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _row(r):
    if not r:
        return None
    d = dict(r)
    d["participants"] = json.loads(d["participants"])
    return d


def get(conn, discussion_id):
    return _row(conn.execute(
        "SELECT * FROM discussions WHERE id=?",
        (discussion_id,)).fetchone())


def list_discussions(conn, limit=50):
    rows = conn.execute(
        "SELECT * FROM discussions ORDER BY id DESC LIMIT ?",
        (max(1, min(200, int(limit))),)).fetchall()
    return [_row(r) for r in rows]


def current_speaker(disc):
    if disc["status"] == "kesimpulan":
        return disc["moderator"]
    if disc["status"] != "jalan":
        return None
    return disc["participants"][disc["turn_index"]]


def start(conn, topic, participants, moderator=None, rounds=None,
          created_by="bos", cfg=None):
    """Mulai diskusi. Mengembalikan (discussion_id, pembicara_pertama).

    Pembicara pertama belum dibangunkan di sini; pemanggil mengirim
    prompt giliran lewat scheduler supaya modul ini bebas thread.
    """
    cfg = {**DEFAULT_CFG, **(cfg or {})}
    topic = str(topic or "").strip()
    if not topic:
        raise DiscussionRejected("topik diskusi kosong")
    seen = list(dict.fromkeys(participants or []))
    if len(seen) < 2:
        raise DiscussionRejected("diskusi butuh minimal 2 peserta")
    if len(seen) > cfg["max_participants"]:
        raise DiscussionRejected(
            f"peserta maks {cfg['max_participants']} divisi")
    moderator = moderator or seen[0]
    if moderator not in seen:
        raise DiscussionRejected("moderator harus salah satu peserta")
    rounds = cfg["default_rounds"] if rounds is None else rounds
    if isinstance(rounds, bool) or not isinstance(rounds, int) \
            or not 1 <= rounds <= cfg["max_rounds"]:
        raise DiscussionRejected(
            f"ronde harus 1 sampai {cfg['max_rounds']}")
    open_count = conn.execute(
        "SELECT COUNT(*) AS c FROM discussions WHERE status IN "
        "('jalan','kesimpulan')").fetchone()["c"]
    if open_count >= cfg["max_open"]:
        raise DiscussionRejected(
            f"sudah ada {open_count} diskusi terbuka "
            f"(maks {cfg['max_open']}), tutup satu dulu")
    thread_id = bus.create_thread(
        conn, created_by, f"Diskusi: {topic[:120]}", seen)
    cur = conn.execute(
        "INSERT INTO discussions(thread_id, topic, moderator, "
        "participants, rounds, current_round, turn_index, status, "
        "created_by, created_at, updated_at) "
        "VALUES(?,?,?,?,?,1,0,'jalan',?,?,?)",
        (thread_id, topic[:500], moderator, json.dumps(seen), rounds,
         created_by, _now(), _now()))
    discussion_id = cur.lastrowid
    conn.commit()
    audit.log(conn, created_by, "start_discussion",
              {"discussion": discussion_id, "thread": thread_id,
               "participants": seen, "moderator": moderator,
               "rounds": rounds})
    return discussion_id, seen[0]


def transcript(conn, disc):
    """Baris pendapat peserta saja, tanpa prompt sistem."""
    rows = bus.thread_messages(conn, disc["thread_id"])
    return [m for m in rows if m["kind"] in ("discuss", "conclusion")]


def prompt_for(conn, disc):
    """Isi pesan sistem untuk pembicara yang sedang giliran."""
    speaker = current_speaker(disc)
    lines = [f"DISKUSI #{disc['id']} topik: {disc['topic']}",
             f"Peserta: {', '.join(disc['participants'])}. "
             f"Moderator: {disc['moderator']}."]
    spoken = transcript(conn, disc)
    if spoken:
        lines.append("Pendapat sejauh ini:")
        for m in spoken:
            lines.append(f"- {m['sender']}: {str(m['body'])[:1200]}")
    else:
        lines.append("Belum ada yang bicara, kamu pembuka.")
    if disc["status"] == "kesimpulan":
        lines.append(
            "Semua ronde selesai. Sebagai moderator, tutup diskusi "
            "dengan SATU aksi discuss_conclude berisi kesimpulan dan "
            "keputusan. Bila ada tindak lanjut nyata, isi task_owner "
            "dan task_title supaya langsung jadi task untuk divisi "
            "itu; bila tidak ada, kosongkan keduanya. Setelah itu "
            "sleep.")
    else:
        lines.append(
            f"Ronde {disc['current_round']} dari {disc['rounds']}, "
            f"sekarang giliranmu ({speaker}). Sampaikan pendapatmu "
            f"dari sudut divisimu dengan SATU aksi discuss_reply "
            f"(discussion_id {disc['id']}), tanggapi pendapat peserta "
            f"lain bila ada, jangan mengulang. Maks sekitar 150 kata. "
            f"Setelah itu sleep, giliran pindah otomatis.")
    return "\n\n".join(lines)


def reply(conn, discussion_id, division, body):
    """Catat pendapat pembicara saat ini, majukan giliran.

    Mengembalikan (disc, pembicara_berikutnya atau None bila masuk
    fase kesimpulan dan moderator yang harus bangun).
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        disc = get(conn, discussion_id)
        if disc is None:
            raise DiscussionRejected(
                f"diskusi {discussion_id} tidak ada")
        if disc["status"] != "jalan":
            raise DiscussionRejected(
                f"diskusi {discussion_id} statusnya {disc['status']}, "
                f"bukan giliran bicara")
        speaker = current_speaker(disc)
        if division != speaker:
            raise DiscussionRejected(
                f"sekarang giliran {speaker}, bukan {division}")
        if not str(body or "").strip():
            raise DiscussionRejected("pendapat kosong")
        conn.execute(
            "INSERT INTO messages(thread_id, sender, recipient, kind, "
            "body, created_at) VALUES(?,?, 'system', 'discuss', ?, ?)",
            (disc["thread_id"], division, str(body)[:4000], _now()))
        turn = disc["turn_index"] + 1
        round_no = disc["current_round"]
        status = "jalan"
        if turn >= len(disc["participants"]):
            turn = 0
            round_no += 1
            if round_no > disc["rounds"]:
                status = "kesimpulan"
                round_no = disc["rounds"]
        conn.execute(
            "UPDATE discussions SET turn_index=?, current_round=?, "
            "status=?, updated_at=? WHERE id=?",
            (turn, round_no, status, _now(), discussion_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    audit.log(conn, division, "discuss_reply",
              {"discussion": discussion_id, "round": disc["current_round"]})
    disc = get(conn, discussion_id)
    return disc, current_speaker(disc)


def conclude(conn, discussion_id, division, conclusion,
             task_owner=None, task_title=None, task_cfg=None):
    """Moderator menutup diskusi; kesimpulan bisa langsung jadi task.

    Mengembalikan (disc, task_id atau None).
    """
    disc = get(conn, discussion_id)
    if disc is None:
        raise DiscussionRejected(f"diskusi {discussion_id} tidak ada")
    if disc["status"] != "kesimpulan":
        raise DiscussionRejected(
            f"diskusi {discussion_id} belum fase kesimpulan "
            f"(status {disc['status']})")
    if division != disc["moderator"]:
        raise DiscussionRejected(
            f"hanya moderator ({disc['moderator']}) yang menutup "
            f"diskusi ini")
    if not str(conclusion or "").strip():
        raise DiscussionRejected("kesimpulan kosong")
    task_id = None
    if task_owner and task_title:
        task_id = tasks.create(
            conn, str(task_title)[:200],
            f"Tindak lanjut diskusi #{discussion_id}: {disc['topic']}\n\n"
            f"Kesimpulan moderator:\n{str(conclusion)[:2000]}",
            task_owner, division, cfg=task_cfg)
    conn.execute(
        "INSERT INTO messages(thread_id, sender, recipient, kind, "
        "body, created_at) VALUES(?,?, 'bos', 'conclusion', ?, ?)",
        (disc["thread_id"], division, str(conclusion)[:4000], _now()))
    conn.execute(
        "UPDATE discussions SET status='selesai', conclusion=?, "
        "task_id=?, updated_at=? WHERE id=?",
        (str(conclusion)[:4000], task_id, _now(), discussion_id))
    conn.execute(
        "UPDATE threads SET status='closed', closed_at=? WHERE id=?",
        (_now(), disc["thread_id"]))
    conn.commit()
    audit.log(conn, division, "discuss_conclude",
              {"discussion": discussion_id, "task": task_id})
    return get(conn, discussion_id), task_id


def close(conn, discussion_id, actor):
    """Bos/manajer menutup diskusi yang macet atau tidak relevan."""
    disc = get(conn, discussion_id)
    if disc is None:
        raise DiscussionRejected(f"diskusi {discussion_id} tidak ada")
    if disc["status"] in ("selesai", "ditutup"):
        raise DiscussionRejected(
            f"diskusi {discussion_id} sudah {disc['status']}")
    conn.execute(
        "UPDATE discussions SET status='ditutup', updated_at=? "
        "WHERE id=?", (_now(), discussion_id))
    conn.execute(
        "UPDATE threads SET status='closed', closed_at=? WHERE id=?",
        (_now(), disc["thread_id"]))
    conn.commit()
    audit.log(conn, actor, "close_discussion",
              {"discussion": discussion_id})
    return get(conn, discussion_id)
