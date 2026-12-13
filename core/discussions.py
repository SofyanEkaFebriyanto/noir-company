"""Mode diskusi internal antar kepala divisi.

Diskusi berjalan di atas bus yang sudah ada: satu thread per diskusi,
giliran bicara bergiliran sesuai urutan peserta, moderator menutup
dengan kesimpulan yang bisa langsung jadi task. Semua pagar lama
tetap berlaku: budget per agent, audit, kill switch, maks giliran.
Tidak ada jalur chat eksternal; transkrip tinggal di thread.
"""
import json
import re
from datetime import datetime, timezone

from core import audit, bus, profiles, tasks

DEFAULT_CFG = {"max_participants": 6, "max_rounds": 3,
               "default_rounds": 2, "max_open": 3,
               "brief_max_participants": 4, "brief_rounds": 2}
STATUSES = {"jalan", "kesimpulan", "selesai", "ditutup"}

# Routing adaptif brief Bos: kata kunci per divisi. Skor juga ditambah
# irisan token brief dengan teks profil (identity+soul+skills), jadi
# divisi yang profilnya diperdalam otomatis lebih mudah terpilih.
ROUTE_KEYWORDS = {
    "product": {"prioritas", "goal", "roadmap", "strategi", "rencana",
                "keputusan", "tenggat", "deadline", "tujuan"},
    "research": {"riset", "tren", "berita", "intel", "kompetitor",
                 "sumber", "fakta", "teknologi", "ai", "data",
                 "video", "peluang"},
    "engineering": {"kode", "code", "program", "aplikasi", "app",
                    "website", "api", "bug", "error", "server",
                    "deploy", "database", "sistem", "teknis",
                    "script", "fitur", "pengembangan", "otomatis"},
    "marketing": {"konten", "content", "branding", "pemasaran",
                  "sosmed", "instagram", "tiktok", "caption",
                  "iklan", "audiens", "promosi", "viral", "personal"},
    "finance": {"saham", "investasi", "keuangan", "emas", "gold",
                "forex", "crypto", "kripto", "dividen", "idx",
                "pasar", "uang", "trading", "portofolio"},
    "design": {"desain", "design", "logo", "visual", "ui", "ux",
               "tampilan", "warna", "tipografi"},
    "security": {"keamanan", "security", "pentest", "celah",
                 "vulnerability", "serangan"},
    "testing": {"test", "testing", "qa", "kualitas", "regression"},
    "sales": {"penjualan", "sales", "prospek", "klien", "pipeline"},
    "support": {"dukungan", "support", "keluhan", "bantuan"},
    "academic": {"belajar", "sekolah", "materi", "ujian", "kuliah",
                 "pelajaran"},
    "healthcare": {"kesehatan", "medis", "pasien", "sakit"},
    "gis": {"peta", "gis", "lokasi", "geografi", "wilayah"},
    "game-development": {"game", "gim", "permainan", "gameplay"},
    "spatial-computing": {"xr", "vr", "ar", "spatial", "metaverse"},
    "paid-media": {"ads", "paid", "campaign", "iklanberbayar"},
    "project-management": {"sprint", "backlog", "milestone",
                           "proyek", "manajemen"},
    "specialized": set(),
}
STOPWORDS = {
    "dan", "yang", "untuk", "dengan", "adalah", "ini", "itu", "dari",
    "pada", "ke", "di", "of", "the", "a", "an", "to", "for", "and",
    "bantu", "buatkan", "buatlah", "tolong", "saya", "gw", "gue",
    "aku", "kamu", "kita", "ada", "akan", "bisa", "perlu", "minta",
    "hasil", "hasilnya", "tentang", "mengenai", "supaya", "agar",
    "lagi", "sama", "juga", "tidak", "nggak", "ya", "dong",
}
# Urutan isi bila skor seri/kosong: riset & teknik dulu, koordinator
# selalu hadir sebagai moderator lewat jalur terpisah.
FILL_ORDER = ["research", "engineering", "product", "marketing",
              "finance"]


def _tokens(text):
    return [t for t in re.findall(r"[a-z][a-z0-9-]{1,}", str(text or "").lower())
            if t not in STOPWORDS]


class DiscussionRejected(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def plan_brief(text, candidates, cfg=None):
    """Rencanakan diskusi brief Bos secara adaptif.

    candidates: [{"division", "name", "active", "profile_text"}].
    Skor tiap kandidat = 3x kata kunci rute yang kena + 1x token unik
    brief yang ada di teks profil + 3x bila nama divisi disebut.
    Peserta diambil dari kandidat aktif berskor > 0 (maks
    brief_max_participants), moderator Product bila aktif, sisanya
    diisi urutan FILL_ORDER sampai minimal 2 peserta. Divisi tidak
    aktif hanya ikut dalam peta skor (transparansi), tidak dipilih.
    Mengembalikan dict {participants, moderator, rounds, scores}.
    """
    cfg = {**DEFAULT_CFG, **(cfg or {})}
    if not str(text or "").strip():
        raise DiscussionRejected("brief kosong")
    brief_tokens = set(_tokens(text))
    scores = {}
    for cand in candidates:
        div = cand["division"]
        score = 0
        score += 3 * len(brief_tokens & ROUTE_KEYWORDS.get(div, set()))
        profile_tokens = set(_tokens(cand.get("profile_text") or ""))
        score += len({t for t in brief_tokens & profile_tokens
                      if len(t) >= 3})
        for part in div.replace("-", " ").split():
            if part in brief_tokens:
                score += 3
        scores[div] = score
    active = [c["division"] for c in candidates if c.get("active")]
    if len(active) < 2:
        raise DiscussionRejected(
            "divisi aktif kurang dari 2, brief perusahaan tidak bisa "
            f"dibentuk (aktif: {', '.join(active) or 'tidak ada'})")
    priority = {d: i for i, d in enumerate(FILL_ORDER)}
    ranked = sorted(active, key=lambda d: (-scores.get(d, 0),
                                           priority.get(d, 99), d))
    moderator = "product" if "product" in active else ranked[0]
    cap = max(2, min(int(cfg.get("brief_max_participants", 4)),
                     int(cfg.get("max_participants", 6))))
    participants = [moderator]
    for div in ranked:
        if len(participants) >= cap:
            break
        if div != moderator and scores.get(div, 0) > 0:
            participants.append(div)
    for div in ranked:  # isi sampai minimal 2 peserta
        if len(participants) >= 2:
            break
        if div not in participants:
            participants.append(div)
    rounds = cfg.get("brief_rounds", cfg["default_rounds"])
    if isinstance(rounds, bool) or not isinstance(rounds, int) \
            or not 1 <= rounds <= cfg["max_rounds"]:
        rounds = cfg["default_rounds"]
    return {"participants": participants, "moderator": moderator,
            "rounds": rounds,
            "scores": {d: scores.get(d, 0) for d in active}}


def _candidates(agents_dir):
    out = []
    for div in profiles.list_divisions(agents_dir):
        try:
            profile = profiles.load_profile(agents_dir, div)
        except Exception:
            continue
        skills_text = " ".join(profile.skills.values())
        out.append({
            "division": div,
            "name": profile.name,
            "active": bool(profile.config.get("active_v1")),
            "profile_text": f"{profile.identity} {profile.soul} "
                            f"{skills_text}",
        })
    return out


def start_brief(conn, text, agents_dir, created_by="bos", cfg=None):
    """Brief Bos -> diskusi adaptif. Mengembalikan (discussion_id, plan).

    Pemanggil wajib memanggil prompt giliran lewat scheduler (seperti
    start_discussion) supaya modul ini bebas thread.
    """
    plan = plan_brief(text, _candidates(agents_dir), cfg)
    discussion_id, _ = start(
        conn, str(text).strip(), plan["participants"],
        moderator=plan["moderator"], rounds=plan["rounds"],
        created_by=created_by, cfg=cfg, brief_mode=True)
    return discussion_id, plan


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
          created_by="bos", cfg=None, brief_mode=False,
          external_mode=False):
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
    topic_cap = 1000 if brief_mode else 500
    cur = conn.execute(
        "INSERT INTO discussions(thread_id, topic, moderator, "
        "participants, rounds, current_round, turn_index, status, "
        "brief_mode, external_mode, created_by, created_at, updated_at) "
        "VALUES(?,?,?,?,?,1,0,'jalan',?,?,?,?,?)",
        (thread_id, topic[:topic_cap], moderator, json.dumps(seen),
         rounds, 1 if brief_mode else 0, 1 if external_mode else 0,
         created_by, _now(), _now()))
    discussion_id = cur.lastrowid
    conn.commit()
    audit.log(conn, created_by, "start_discussion",
              {"discussion": discussion_id, "thread": thread_id,
               "participants": seen, "moderator": moderator,
               "rounds": rounds, "brief_mode": bool(brief_mode),
               "external_mode": bool(external_mode)})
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
        if disc.get("brief_mode"):
            lines.append(
                "Semua ronde selesai. Brief ini brief Bos: kesimpulan "
                "WAJIB jadi task. Tutup dengan SATU aksi "
                "discuss_conclude berisi keputusan final yang "
                "mensintesis usulan dan kritik terbaik, dan WAJIB isi "
                "task_owner (divisi paling tepat mengerjakan hasil "
                "akhir) dan task_title (judul hasil konkret). "
                "Kesimpulan tanpa task ditolak sistem. Setelah itu "
                "sleep.")
        else:
            lines.append(
                "Semua ronde selesai. Sebagai moderator, tutup diskusi "
                "dengan SATU aksi discuss_conclude berisi kesimpulan dan "
                "keputusan. Bila ada tindak lanjut nyata, isi task_owner "
                "dan task_title supaya langsung jadi task untuk divisi "
                "itu; bila tidak ada, kosongkan keduanya. Setelah itu "
                "sleep.")
    elif disc["current_round"] > 1:
        lines.append(
            f"Ronde {disc['current_round']} dari {disc['rounds']} "
            f"(ronde kritik), sekarang giliranmu ({speaker}). Dengan "
            f"SATU aksi discuss_reply (discussion_id {disc['id']}): "
            f"kritik usulan peserta lain yang paling lemah atau paling "
            f"berisiko untuk brief ini, sebut kelemahannya secara "
            f"spesifik dan beri perbaikan konkret yang bisa langsung "
            f"dipakai moderator. Jangan ajukan usul baru dari nol dan "
            f"jangan mengulang pendapatmu ronde lalu. Maks sekitar 150 "
            f"kata. Setelah itu sleep, giliran pindah otomatis.")
    else:
        lines.append(
            f"Ronde {disc['current_round']} dari {disc['rounds']}, "
            f"sekarang giliranmu ({speaker}). Sampaikan usulanmu dari "
            f"sudut divisimu dengan SATU aksi discuss_reply "
            f"(discussion_id {disc['id']}): pendekatan yang kamu "
            f"usulkan, alasan singkat, dan risiko utamanya. Tanggapi "
            f"usulan yang sudah masuk bila ada, jangan mengulang. "
            f"Maks sekitar 150 kata. Setelah itu sleep, giliran "
            f"pindah otomatis.")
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
    if disc.get("brief_mode") and not (task_owner and task_title):
        raise DiscussionRejected(
            "brief Bos wajib ditutup sebagai task: isi task_owner "
            "dan task_title")
    task_id = None
    if task_owner and task_title:
        if disc.get("brief_mode"):
            description = (
                f"Brief Bos (diskusi #{discussion_id}, moderator "
                f"{disc['moderator']}, peserta "
                f"{', '.join(disc['participants'])}):\n"
                f"{str(disc['topic'])[:1000]}\n\n"
                f"Kesimpulan moderator:\n{str(conclusion)[:2000]}\n\n"
                f"Selesaikan brief ini secara utuh dari kesimpulan "
                f"di atas; tutup task dengan result yang menjawab "
                f"brief asli.")
        else:
            description = (
                f"Tindak lanjut diskusi #{discussion_id}: "
                f"{disc['topic']}\n\n"
                f"Kesimpulan moderator:\n{str(conclusion)[:2000]}")
        task_id = tasks.create(
            conn, str(task_title)[:200], description,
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


def get_by_task(conn, task_id):
    """Diskusi brief yang task hasilnya (atau task revisi review) ini."""
    row = conn.execute(
        "SELECT * FROM discussions WHERE task_id=? "
        "OR review_task_id=? ORDER BY id DESC LIMIT 1",
        (task_id, task_id)).fetchone()
    return _row(row)


def set_review_task(conn, discussion_id, task_id):
    conn.execute(
        "UPDATE discussions SET review_task_id=?, updated_at=? "
        "WHERE id=?", (task_id, _now(), discussion_id))
    conn.commit()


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
