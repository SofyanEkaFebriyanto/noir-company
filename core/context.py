"""Rakit konteks satu langkah agent: profil + policy + inbox + budget."""

ACTION_FORMAT = """## Format jawaban wajib

Jawab HANYA dengan satu blok JSON aksi, tanpa teks lain:

- Kirim pesan ke kepala divisi lain:
  {"action":"send_message","to":"<divisi>","thread_id":<id atau null>,"title":"<judul bila thread baru>","body":"<isi>"}
- Laporan ke Bos:
  {"action":"report","title":"<judul>","body":"<isi laporan>"}
- Catat ke memory pribadimu:
  {"action":"update_memory","append":"<catatan singkat>"}
- Tidur (tidak ada kerjaan berguna saat ini):
  {"action":"sleep","reason":"<alasan singkat>"}

Satu aksi per langkah. Setelah aksi dijalankan kamu menerima hasilnya
dan boleh lanjut langkah berikutnya, maks 8 langkah per bangun. Setiap
langkah memotong budget harianmu. Kalau tidak ada yang berguna, tidur.
Jangan mengarang fakta; kalau butuh data yang tidak kamu punya, minta
ke divisi terkait atau laporkan ke Bos apa adanya."""


def build_messages(profile, policy_text, inbox, budget_left,
                   step_results, peers=None):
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
        f"{ACTION_FORMAT}")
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
    steps = ""
    if step_results:
        steps = "\n\n## Hasil langkahmu barusan\n" + "\n".join(
            f"- {r}" for r in step_results)
    user = (
        f"## Memory pribadimu\n\n{memory_tail}\n\n"
        f"## Inbox belum dibaca\n\n{inbox_text}\n\n"
        f"## Sisa budget hari ini\n\n"
        f"Panggilan LLM: {budget_left.get('llm_calls', '?')}, "
        f"pesan terkirim: {budget_left.get('messages', '?')}"
        f"{steps}\n\n"
        f"Putuskan satu aksi berikutnya sebagai {profile.name}, "
        f"kepala divisi {profile.division}.")
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]
