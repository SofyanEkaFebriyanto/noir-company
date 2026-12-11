"""Rakit konteks satu langkah agent: profil + policy + inbox + budget."""

ACTION_FORMAT = """## Format jawaban wajib

Jawab HANYA dengan satu blok JSON aksi, tanpa teks lain:

- Kirim pesan ke kepala divisi lain:
  {"action":"send_message","to":"<divisi>","thread_id":<id atau null>,"title":"<judul bila thread baru>","body":"<isi>"}
- Laporan ke Bos:
  {"action":"report","title":"<judul>","body":"<isi laporan>"}
- Buat task untuk dirimu atau delegasi ke kepala lain:
  {"action":"create_task","title":"<judul>","description":"<detail>","owner":"<divisi>","parent_id":<id task induk atau null>}
- Perbarui task milikmu (status: jalan/menunggu_approval/selesai/gagal; selesai wajib result):
  {"action":"update_task","task_id":<id>,"status":"<status>","result":"<hasil bila selesai>"}
- Pakai tool (tier baca: read_file, list_dir, search_text, fetch_url; tier tulis: write_file, append_file di folder divisimu; tier eksekusi: run_command):
  {"action":"tool","name":"<nama tool>","args":{...}}
  run_command args: {"argv":["python3","work/<divisimu>/script.py"]} tanpa shell, cwd folder divisimu, timeout 60 detik. Perintah di luar allowlist Bos ditolak; bila memang perlu, minta request_approval dengan field "command":{"argv":[...],"cwd":"work/<divisimu>"} lalu jalankan ulang dengan "approval_id" setelah disetujui. Argv approval ditafsirkan relatif cwd persis seperti tertulis.
- Minta persetujuan Bos untuk langkah yang menyentuh uang, kirim keluar, hapus data, atau data pelanggan:
  {"action":"request_approval","kind":"uang|kirim_keluar|hapus|data_pelanggan","title":"<judul>","detail":"<rencana persisnya>","recommendation":"<rekomendasimu>","task_id":<id atau null>}
- Mulai diskusi internal dengan kepala divisi lain (kamu moderatornya, peserta bicara bergiliran per ronde, kamu menutup dengan kesimpulan):
  {"action":"start_discussion","topic":"<topik>","participants":["<divisimu>","<divisi lain>"],"rounds":2}
- Sampaikan pendapat saat giliran diskusimu tiba (prompt sistem menyebut discussion_id-nya):
  {"action":"discuss_reply","discussion_id":<id>,"body":"<pendapatmu>"}
- Tutup diskusi sebagai moderator setelah semua ronde selesai (task_owner dan task_title opsional, isi bila ada tindak lanjut nyata):
  {"action":"discuss_conclude","discussion_id":<id>,"conclusion":"<kesimpulan dan keputusan>","task_owner":"<divisi atau null>","task_title":"<judul task atau null>"}
- Catat ke memory pribadimu:
  {"action":"update_memory","append":"<catatan singkat>"}
- Tidur (tidak ada kerjaan berguna saat ini):
  {"action":"sleep","reason":"<alasan singkat>"}

Satu aksi per langkah. Setelah aksi dijalankan kamu menerima hasilnya
dan boleh lanjut langkah berikutnya, maks 8 langkah per bangun. Setiap
langkah memotong budget harianmu.
Task aktif milikmu adalah pekerjaan utama bangun ini. Kerjakan sampai
tuntas dalam bangun yang sama bila bisa: pakai tool yang brief minta
(misalnya write_file untuk file hasil), lalu tutup dengan update_task
status selesai berisi result, atau gagal berisi alasannya. Laporan
report ke Bos BUKAN pengganti update_task dan bukan tanda task selesai.
Dilarang sleep selama task aktif belum kamu update, kecuali task itu
menunggu approval Bos atau input divisi lain yang belum datang; sebut
penantian itu di alasan sleep. Bila langkah habis sebelum tuntas,
update_task status jalan dengan progres terakhir sebelum sleep.
Kalau tidak ada task aktif dan tidak ada yang berguna, tidur.
Jangan mengarang fakta; kalau butuh data yang tidak kamu punya, minta
ke divisi terkait atau laporkan ke Bos apa adanya."""


def build_messages(profile, policy_text, inbox, budget_left,
                   step_results, peers=None, active_tasks=None,
                   pending_approvals=None, goals_block="",
                   max_steps=8):
    peers = peers or []
    peer_lines = "\n".join(
        f"- {p['division']}: {p['name']}" for p in peers
        if p["division"] != profile.division) or "- (belum ada rekan)"
    skills = ""
    if profile.skills:
        skills = "\n\n## Skill divisimu\n" + "\n\n".join(
            f"### {name}\n{body}" for name, body in profile.skills.items())
    system = (
        f"{profile.identity}\n\n{profile.soul}{skills}\n\n"
        f"## Policy perusahaan\n\n{policy_text}\n\n"
        f"## Rekan kepala divisi\n\n{peer_lines}\n\n"
        + ACTION_FORMAT.replace(
            "maks 8 langkah per bangun",
            f"maks {max_steps} langkah per bangun"))
    memory_tail = profile.memory[-4000:] if profile.memory else "(kosong)"
    if inbox:
        parts, total = [], 0
        for m in inbox:
            body = str(m["body"])[:4000]
            total += len(body)
            if total > 12000:
                parts.append("[inbox dipotong: terlalu panjang, "
                             "minta ringkasan pengirim]")
                break
            parts.append(
                f"[thread {m['thread_id']} | {m.get('thread_title','')} | "
                f"dari {m['sender']} | {m['kind']}]\n{body}")
        inbox_text = "\n\n".join(parts)
    else:
        inbox_text = "(tidak ada pesan baru)"
    def _flat(text):
        return " ".join(str(text).split())
    task_lines = "\n".join(
        f"- #{t['id']} [{t['status']}] {_flat(t['title'])} "
        f"(dari {t['created_by']})"
        + (f": {_flat(t['description'])[:2000]}"
           if t.get("description") else "")
        for t in (active_tasks or [])) or "(tidak ada task aktif)"
    approval_lines = "\n".join(
        f"- #{a['id']} [{a['kind']}] {a['title']} (menunggu Bos)"
        for a in (pending_approvals or []))
    approval_block = (
        f"## Approval menunggu keputusan Bos\n\n{approval_lines}\n\n"
        if approval_lines else "")
    steps = ""
    if step_results:
        steps = "\n\n## Hasil langkahmu barusan\n" + "\n".join(
            f"- {r}" for r in step_results)
    user = (
        f"## Memory pribadimu\n\n{memory_tail}\n\n"
        f"## Inbox belum dibaca\n\n{inbox_text}\n\n"
        f"## Task aktif milikmu\n\n{task_lines}\n\n"
        f"{goals_block}"
        f"{approval_block}"
        f"## Sisa budget hari ini\n\n"
        f"Panggilan LLM: {budget_left.get('llm_calls', '?')}, "
        f"pesan terkirim: {budget_left.get('messages', '?')}"
        f"{steps}\n\n"
        f"Putuskan satu aksi berikutnya sebagai {profile.name}, "
        f"kepala divisi {profile.division}.")
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]
