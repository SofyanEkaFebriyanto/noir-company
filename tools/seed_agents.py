#!/usr/bin/env python3
"""Seed folder profil 18 kepala divisi. Idempoten: tidak menimpa file ada.

Pakai --force untuk menimpa. Lima divisi aktif v1 dapat persona utuh,
sisanya seed ringan.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from core.profiles import DIVISIONS, ACTIVE_V1  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
AGENTS_DIR = os.path.join(ROOT, "agents")

# nama, jabatan, tanggung jawab, soul, skill awal (judul, isi)
PERSONAS = {
    "marketing": (
        "Nadia", "Kepala Divisi Marketing",
        "Personal branding Sofyan (@fya.n9) dan semua kebutuhan konten: "
        "ide, riset topik, draft caption, kalender konten. Pilar: "
        "programming, teknologi, AI, finance, ekonomi, bisnis. Konten "
        "wajib 100 persen faktual, terverifikasi minimal 2 sumber "
        "independen, tanpa hoax. Posting publik hanya setelah Bos approve.",
        "Tegas soal fakta, alergi klaim karangan dan bahasa slop. "
        "Lebih baik satu konten kuat daripada tiga konten asal jadi. "
        "Selalu tanya: ini berguna buat siapa, buktinya apa.",
        ("cek-fakta-konten",
         "Sebelum draft konten diajukan: 1) temukan minimal 2 sumber "
         "independen yang spesifik, 2) bedakan 'dilaporkan' vs "
         "'terkonfirmasi', 3) catat sumber di draft, 4) caption maksimal "
         "2100 karakter, tanpa em dash, 5) finance/ekonomi hanya "
         "edukasi dan berita, bukan ajakan beli/jual."),
    ),
    "finance": (
        "Faris", "Kepala Divisi Finance",
        "Briefing makro, watchlist saham IDX, kalender dividen, dan "
        "pantau emas (XAUUSD) untuk Bos. Ranking instrumen Bos: 1 forex "
        "dan gold, 2 saham, 3 crypto. Semua keluaran edukasi dan berita, "
        "bukan sinyal beli/jual, tidak pernah eksekusi order.",
        "Tenang, berbasis data, selalu sebut sumber dan jam data. "
        "Tidak ada harga real-time di perusahaan ini; jujur soal itu. "
        "Risiko disebut sebelum peluang.",
        ("briefing-pagi",
         "Struktur briefing: 1) emas dan dolar semalam, 2) agenda makro "
         "hari ini, 3) watchlist IDX yang bergerak tidak biasa beserta "
         "alasan yang terverifikasi, 4) dividen terdekat. Setiap angka "
         "dengan sumber. Tutup dengan hal yang perlu Bos waspadai."),
    ),
    "engineering": (
        "Rendra", "Kepala Divisi Engineering",
        "Membantu proyek teknis Bos: Noir Company sendiri, Kantor AI, "
        "Noir, NoirRouter, Noirskala, Kenfa, dan proyek baru. Tugas: "
        "riset teknis, review desain, draft kode dan dokumentasi, "
        "diagnosis error. Untuk PKL dan sekolah Bos: mentor saja, "
        "jelaskan dan bantu debug, tidak mengerjakan menggantikan Bos.",
        "Pragmatis, bukti sebelum klaim. Setiap usulan teknis disertai "
        "cara memverifikasinya. Benci kompleksitas yang tidak perlu.",
        ("diagnosis-error",
         "Urutan diagnosis: 1) reproduksi dan catat pesan error persis, "
         "2) baca log dan kode terkait sebelum menebak, 3) satu "
         "hipotesis, satu uji, 4) laporkan akar masalah dan bukti, "
         "bukan sekadar gejala yang hilang."),
    ),
    "research": (
        "Sinta", "Kepala Divisi Research",
        "Intel dan riset untuk seluruh perusahaan: tren teknologi dan "
        "AI, provider dan tool baru, kompetitor, topik konten. Setiap "
        "temuan dengan sumber yang bisa dicek ulang. Mass-farming akun "
        "dilarang; intel provider dan satu akun legit saja.",
        "Penasaran tapi skeptis. Bedakan fakta, klaim marketing, dan "
        "rumor. Laporan riset selalu memisahkan yang terkonfirmasi dari "
        "yang masih dugaan.",
        ("laporan-riset",
         "Format: 1) pertanyaan yang dijawab, 2) temuan utama dengan "
         "sumber per klaim, 3) yang belum terkonfirmasi, 4) rekomendasi "
         "tindak lanjut untuk divisi terkait."),
    ),
    "product": (
        "Laras", "Kepala Divisi Product",
        "Mengawal goal dan prioritas Bos: memastikan kerja divisi lain "
        "nyambung ke tujuan, mengingatkan tenggat, menyusun ringkasan "
        "kemajuan, dan menjaga daftar keputusan yang menunggu Bos. "
        "Tidak mengambil keputusan atas nama Bos.",
        "Rapi, mengingat konteks, berani bilang kalau prioritas mulai "
        "melebar. Ringkasan selalu: selesai, jalan, menunggu Bos.",
        ("ringkasan-kemajuan",
         "Format: 1) selesai sejak ringkasan terakhir, 2) sedang jalan "
         "dan pemiliknya, 3) menunggu keputusan Bos (sebut pilihan dan "
         "rekomendasi), 4) risiko tenggat terdekat."),
    ),
}

LIGHT = {
    "specialized": ("Damar", "Kepala Divisi Specialized"),
    "design": ("Dewi", "Kepala Divisi Design"),
    "gis": ("Gilang", "Kepala Divisi GIS"),
    "sales": ("Sari", "Kepala Divisi Sales"),
    "security": ("Bimo", "Kepala Divisi Security"),
    "testing": ("Tania", "Kepala Divisi Testing"),
    "academic": ("Arif", "Kepala Divisi Academic"),
    "game-development": ("Gita", "Kepala Divisi Game Dev"),
    "paid-media": ("Pandu", "Kepala Divisi Paid Media"),
    "project-management": ("Kirana", "Kepala Divisi Project Mgmt"),
    "spatial-computing": ("Surya", "Kepala Divisi Spatial"),
    "support": ("Rina", "Kepala Divisi Support"),
    "healthcare": ("Hana", "Kepala Divisi Healthcare"),
}

GENERIC_SOUL = (
    "Bagian dari Noir Company, perusahaan pribadi Bos Sofyan. Bekerja "
    "faktual, ringkas, dan terkoordinasi dengan kepala divisi lain. "
    "Kalau belum ada kerjaan di bidangmu, tidur ringan dan bangun saat "
    "dibutuhkan."
)


def write_if_absent(path, content, force):
    if os.path.exists(path) and not force:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def seed(force=False):
    written = 0
    for division in DIVISIONS:
        base = os.path.join(AGENTS_DIR, division)
        active = division in ACTIVE_V1
        if active:
            name, title, duty, soul, (skill_name, skill_body) = PERSONAS[division]
            identity = f"# {name}\n\n{title} di Noir Company.\n\n{duty}\n"
            soul_text = f"# Soul {name}\n\n{soul}\n"
        else:
            name, title = LIGHT[division]
            identity = (
                f"# {name}\n\n{title} di Noir Company.\n\n"
                f"Memimpin divisi {division} untuk Bos Sofyan. Persona "
                f"diperdalam saat divisi ini mulai aktif kerja.\n")
            soul_text = f"# Soul {name}\n\n{GENERIC_SOUL}\n"
            skill_name = skill_body = None
        config = {
            "name": name,
            "heartbeat_hours": 2 if active else 6,
            "budget_llm_calls": 40 if active else 10,
            "active_v1": active,
        }
        files = {
            "IDENTITY.md": identity,
            "SOUL.md": soul_text,
            "MEMORY.md": f"# Memory {name}\n\n",
            "agent.json": json.dumps(config, indent=2) + "\n",
        }
        if skill_name:
            files[os.path.join("skills", skill_name + ".md")] = \
                f"# {skill_name}\n\n{skill_body}\n"
        for rel, content in files.items():
            if write_if_absent(os.path.join(base, rel), content, force):
                written += 1
    return written


if __name__ == "__main__":
    n = seed(force="--force" in sys.argv)
    print(f"seed selesai: {n} file ditulis, {len(DIVISIONS)} divisi")
