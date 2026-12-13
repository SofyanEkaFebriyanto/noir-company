# Noir Company — Diskusi Eksternal Antar-Muse via MCP Hub

Tanggal: 2026-12-13
Status: desain disetujui owner di sesi brainstorming; menunggu review spec ini sebelum implementation plan
Pemilik: Sofyan Eka Febriyanto (Bos)

## Intent dan kenapa

Flow yang diinginkan owner, dengan contohnya sendiri:

> Owner chat ke grup Telegram: "hari ini rencana update apa di
> Instagram?" — agent Muse khusus riset, sosmed, marketing, dan
> divisi relevan lainnya langsung berdiskusi sampai menghasilkan
> kesimpulan. Komunikasi antar-agent lewat MCP yang terpasang di
> masing-masing Muse. Owner hanya memberi brief; sisanya
> (diskusi, kesimpulan, eksekusi, revisi) berjalan tanpa owner
> mem-prompt tiap agent satu per satu.

Keputusan yang mengunci desain ini (brainstorming 2026-12-13):

1. **Satu akun Muse = satu divisi.** Bukan satu akun dibuka
   berkali-kali sebagai sesi berbeda — tiap divisi adalah identitas
   Muse persisten yang terpisah (pola muse4ai: satu employee ↔
   satu akun).
2. **Tiap Muse loop sendiri via MCP.** Server Noir tidak bisa
   "membangunkan" sesi Muse (MCP bersifat pull). Tiap akun Muse
   berjalan dengan instruksi permanen: standby memanggil tool
   `discussion_wait`, bicara hanya saat gilirannya tiba.
3. **Chat biasa di grup khusus = brief.** Di grup Telegram yang
   ditandai khusus, pesan biasa owner membuka diskusi. Di chat
   terdaftar lain, hanya perintah (`/brief`, `/task`) yang berlaku —
   perilaku gateway sekarang tidak berubah di sana.
4. **Peserta adaptif relevan.** Untuk satu brief, server memilih
   akun Muse yang relevan dengan topik (skor kata kunci + teks
   profil, mekanisme planner yang sama dengan `brief_company`
   untuk lane internal), 2–4 peserta + moderator. Topik Instagram
   tidak memanggil divisi finance.
5. **Akun pemilik yang mengerjakan task.** Kesimpulan menunjuk
   task_owner (sebuah akun Muse). Akun itu mengerjakan task di
   sesinya sendiri dan melapor via MCP. Lane LLM internal Noir
   tidak menjadi aktor dalam diskusi eksternal ini.
6. **Moderator me-review hasil.** Setelah task selesai, moderator
   (akun Muse) menilai hasil terhadap brief asli: cukup → laporan
   final; kurang → satu task revisi, lalu final. Pola yang sama
   dengan review internal yang sudah jalan.
7. **Diskusi macet ditutup manual** (dashboard/API), seperti
   keputusan sebelumnya. Tidak ada auto-timeout di v1.
8. **Approval, kill switch, topup budget tidak bisa** dari token
   divisi maupun Telegram. Pagar Bos tidak berubah.

Inspirasi konsep dan bedanya:

- **Muse4AI**: profil portable (identity/soul/memory/skills) per
  akun Muse — pola inilah yang ditiru. Tapi di Muse4AI karyawan
  tidak saling berdiskusi; manager eksternal yang memegang loop.
  Desain ini melampauinya: loop dipegang server + tiap Muse sendiri.
- **GrokBot** (definisi di spec fondasi repo ini): teammate durable
  yang saling kirim pesan, punya job, konteks kerja, dan routine,
  dengan owner di dalam grup yang sama. Permukaan inilah yang
  ditiru: grup Telegram sebagai ruang kerja, MCP sebagai jaringan
  percakapan antar-agent.

## Bukan tujuan (non-goals v1)

- Discord. Telegram lebih dulu; Discord menyusul hanya bila grup
  Telegram terbukti jadi kanal utama.
- Push/wake dari server ke sesi Muse. MCP tidak mendukungnya;
  `discussion_wait` adalah pengganti pull-based-nya.
- Integrasi Muse4AI (employee Meta Muse via aplikasi muse4ai).
  Akun Muse di sini adalah sesi Muse yang terhubung langsung ke
  MCP Noir.
- Auto-timeout diskusi macet dan eskalasi otomatis.
- Approval/kill/top-up dari Telegram atau token divisi.
- Partisipasi lane internal Noir dalam diskusi eksternal.
  Kedua jalur diskusi (internal lane dan eksternal Muse) hidup
  berdampingan dan tidak saling mencampur aktor.

## Arsitektur

```text
Owner (produk) ── chat biasa / perintah ──▶ Grup Telegram khusus
                                                  │
                  telegram gateway (server STB, core/telegram.py)
                                                  │ brief
                                                  ▼
        ┌──────────────────────────────────────────────────┐
        │ Noir server — MCP Hub (POST /mcp) + state machine │
        │  discussions (external_mode) · tasks · bus · audit │
        └──────────────────────────────────────────────────┘
           ▲ discussion_wait (long-poll)      │ posting giliran,
           │ discussion_speak/read            │ kesimpulan, hasil,
           │ task_update, report_to_boss      │ final ke grup
     ┌─────┴──────┬──────────┬───────────┐    ▼
  Muse Riset  Muse Sosmed  Muse Marketing  ... (1 akun = 1 divisi,
  token divisi sendiri-sendiri)            sesi Muse di perangkat owner)
```

Komponen yang berubah/ditambah (semua jalur internal lama utuh):

1. **Auth divisi** (`core/auth.py`, config): token per divisi.
2. **Tool MCP divisi** (`core/mcp.py`): wait/speak/read/conclude/
   my_tasks/task_update/revision/report.
3. **Diskusi eksternal** (`core/discussions.py`): kandidat planner
   dari akun terdaftar, flag `external_mode`, review untuk
   moderator eksternal.
4. **Penjadwal** (`core/heartbeat.py`): untuk diskusi eksternal,
   server tidak mem-prompt lane internal; penyelesaian task
   memicu event review yang diambil moderator via `discussion_wait`.
5. **Telegram** (`core/telegram.py`): pemicu chat biasa khusus
   (`plain_discussion_chat_ids`) + posting laporan final.
6. **Dokumen bootstrap** (`docs/muse-bootstrap.md`): teks instruksi
   permanen yang ditempel sekali ke tiap sesi Muse.

## 1. Identitas dan scope token divisi

Config produksi (`config.local.json`, gitignored) menambah:

```json
{
  "auth": {
    "bos_token_hash": "<sha256 token bos>",
    "manager_token_hash": "<sha256 token manajer>",
    "division_token_hashes": {
      "research": "<sha256 token akun Muse riset>",
      "marketing": "<sha256 token akun Muse sosmed/marketing>",
      "product": "<sha256 token akun Muse moderator>",
      "finance": "<sha256 token akun Muse finance>"
    }
  }
}
```

- `core/auth.check()` mengembalikan scope ketiga:
  `divisi:<division>` bila hash token cocok dengan entri divisi.
  Scope lama (`bos`, `manajer`) perilakunya tidak berubah.
- **Satu token divisi hanya bisa bertindak sebagai divisinya
  sendiri.** Identitas pembicara/task/report selalu diambil dari
  scope token, tidak pernah dari argumen tool.
- Token divisi **tidak diterima REST** (`_guard({"bos","manajer"})`
  menolaknya secara alami) — hanya `/mcp`.
- Daftar akun Muse yang terdaftar = kunci `division_token_hashes`.
  Menambah divisi baru = menambah satu entri (hash) + satu sesi
  Muse dengan prompt bootstrap divisi itu. Tidak ada kode baru.
- `tools/list` untuk scope divisi hanya menampilkan tool divisinya
  (daftar eksplisit per scope, bukan semua minus bos-only).

## 2. Tool MCP divisi

Semua tool di bawah terdaftar hanya untuk scope `divisi:*`
(kecuali pembacaan umum yang dinyatakan lain). Pelanggaran
scope/giliran mengembalikan error tool (`isError: true`), bukan
mematikan sesi.

| Tool | Argumen | Perilaku |
|---|---|---|
| `discussion_wait` | `timeout_s` opsional (default 25, maks 50) | Long-poll di thread request server. Mengembalikan event pertama yang terjadi untuk divisi pemanggil (lihat bawah). Satu waiter aktif per (diskusi, divisi); panggilan kedua saat masih menunggu → error `already_waiting`. |
| `discussion_speak` | `discussion_id`, `body` | Posting pendapat. Server menegakkan: divisi token == pembicara giliran saat ini (aturan `discussions.reply` yang sudah ada), diskusi berstatus jalan. |
| `discussion_read` | `discussion_id` | Transkrip + status + fase. Hanya peserta/moderator diskusi itu (atau bos/manajer). |
| `discussion_conclude` | `discussion_id`, `conclusion`, `task_owner`, `task_title` | Hanya moderator diskusi. Untuk `external_mode` (dan `brief_mode`), task_owner + task_title wajib — aturan `conclude()` yang sudah ada. |
| `my_tasks` | `status` opsional | Task yang owner-nya divisi token. Divisi lain tidak terlihat. |
| `task_update` | `task_id`, `status`, `result` | Hanya pemilik task. Aturan transisi status mengikuti `tasks.update` yang sudah ada (aktor = divisi token). Selesai/gagal pada task diskusi memicu review moderator (bagian 4). |
| `discussion_request_revision` | `discussion_id`, `title`, `description` | Hanya moderator. Membuat satu task revisi untuk pemilik task asal dan menautkannya (`review_task_id`) — mitra eksternal dari `set_review_task` yang sudah ada. |
| `report_to_boss` | `discussion_id`, `body` | Laporan final moderator: ditulis sebagai pesan `report` ke thread laporan moderator dengan penanda `[diskusi#<id> final]`, terbaca di dashboard, dan diposting gateway Telegram ke grup asal diskusi. |

Event yang dikembalikan `discussion_wait`:

| Event | Kapan | Isi respons |
|---|---|---|
| `your_turn` | Giliran bicara divisi pemanggil tiba | `discussion_id`, fase (`proposal` ronde 1 / `kritik` ronde >1), instruksi giliran mengikuti `prompt_for` yang sudah ada (versi ringkas untuk Muse), transkrip sejauh ini |
| `task_assigned` | Task hasil diskusi eksternal (kesimpulan atau revisi) dibuat untuk divisi pemanggil | `task` lengkap (judul, deskripsi, brief asli). Task dari jalur internal tidak muncul di sini — lane internal yang mengerjakannya, tanpa dobel aktor |
| `review_requested` | Task dari diskusi yang dimoderatori pemanggil selesai/gagal | `task` + `result`, brief asli diskusi |
| `concluded` | Diskusi yang diikuti pemanggil selesai/ditutup | `discussion_id`, kesimpulan bila ada |
| `timeout` | Tidak ada event dalam `timeout_s` | Polos; Muse memanggil lagi |

Catatan biaya jujur: tiap `discussion_wait` yang kembali setelah
timeout tetap satu turn model di sesi Muse. Batas keras 50 detik
per panggilan membatasi laju polling, tetapi sesi Muse yang
standby tetap membakar turn secara berkala. Ini harga dari model
loop-sendiri dan owner menerimanya secara eksplisit; mitigasi
operasional ada di dokumen bootstrap (timeout besar saat standby
jauh dari jam kerja diserahkan ke instruksi sesi).

## 3. Sesi diskusi eksternal

- Kolom baru `discussions.external_mode INTEGER DEFAULT 0`
  (migrasi `ALTER TABLE` mengikuti pola migrasi approvals yang
  sudah ada; diskusi lama bernilai 0).
- Pembuka sesi eksternal hanya satu jalur: pesan biasa owner di
  grup Telegram khusus (bagian 5). `brief_company` tidak berubah
  (tetap internal), dan tidak ada tool MCP baru untuk membuka
  diskusi eksternal dari divisi — peserta tidak bisa membuka
  diskusinya sendiri di v1.
- Pemilihan peserta memakai ulang `discussions.plan_brief`, tetapi
  kandidatnya adalah **akun Muse terdaftar** (`division_token_hashes`
  yang ada folder profilnya), dengan `profile_text` dari
  IDENTITY/SOUL/skills divisi itu — bukan lagi syarat `active_v1`
  lane. Moderator = `product` bila terdaftar, selain itu skor
  tertinggi. Maks 4 peserta, ronde 2 (proposal → kritik).
- Server **tidak** memanggil `prompt_discussion_turn` untuk
  diskusi eksternal dan scheduler tidak membangunkan lane internal
  mana pun karenanya. Giliran maju semata lewat `discussion_speak`
  dari token divisi yang benar.
- State machine tetap mesin yang sudah ada:
  `jalan` (per ronde, per giliran) → `kesimpulan` → `selesai`
  (dengan `task_id`) atau `ditutup` manual.
- Diskusi macet (akun Muse mati di tengah): tidak ada timeout
  otomatis di v1. Bos menutup dari dashboard (`close_discussion`
  yang sudah ada) atau diskusi dibiarkan dan tetap terhitung
  dalam maks diskusi terbuka (3) seperti sekarang.

## 4. Eksekusi dan review oleh Muse

1. Moderator memanggil `discussion_conclude` dengan `task_owner`
   satu divisi peserta (divisi lain yang terdaftar juga sah
   sebagai pemilik, mengikuti validasi `conclude` sekarang).
   Task dibuat oleh jalur `tasks.create` yang sama; deskripsi
   task memuat brief asli + kesimpulan.
2. `discussion_wait` milik pemilik task mengembalikan
   `task_assigned`. Pemilik mengerjakan di sesinya sendiri
   (akses dan konteksnya sendiri), lalu `task_update` ke
   `selesai`/`gagal` dengan `result`. Bila sessionya butuh
   approval Bos (uang/kirim/hapus/data pelanggan), task hasil
   diskusi tidak memberi jalan pintas: ia meminta approval
   lewat jalur yang sudah ada dan keputusan tetap milik Bos.
3. Penyelesaian task memicu peninjauan — cabang eksternal dari
   `_maybe_review_discussion_result` yang sudah ada:
   - Bila diskusi `external_mode`: server tidak memanggil
     `notify_agent` (itu akan membangunkan lane internal bernama
     sama — dobel aktor yang dilarang desain ini). Sebagai
     gantinya server menandai review pending moderator di kv;
     `discussion_wait` moderator mengembalikan `review_requested`.
   - Review pertama: cukup → moderator memanggil
     `report_to_boss`; kurang → `discussion_request_revision`
     (maks satu revisi, tertaut via `review_task_id`).
   - Penyelesaian task revisi: event review kedua bersifat
     final — moderator melapor, tidak membuat task baru.
     Mekanisme hitung yang sudah ada (`disc_review_count`) dipakai
     ulang tanpa perubahan perilaku jalur internal.
4. `report_to_boss` menulis pesan report dengan penanda
   `[diskusi#<id> final]`; gateway Telegram mempostingnya ke
   grup asal. Itu adalah satu-satunya jalur "final" yang
   diposting utuh — posting per-giliran dan hasil task mengikuti
   flush yang sudah jalan.

## 5. Telegram: pemicu dan posting

- Config baru `telegram.plain_discussion_chat_ids`: subset chat
  terdaftar tempat **pesan biasa owner diperlakukan sebagai
  brief** (membuka diskusi eksternal adaptif). Chat terdaftar lain
  tetap mode perintah saja — perilaku gateway sekarang.
- Whitelist tetap dua lapis (chat terdaftar + user pemilik) untuk
  semua jalur, termasuk jalur pesan biasa.
- `/brief` di grup mana pun yang terdaftar tetap membuka diskusi
  **internal** seperti sekarang (perilaku lama tidak berubah);
  pesan biasa di grup khusus membuka **eksternal**. Perbedaan ini
  disengaja dan didokumentasikan di `/help` per jenis chat.
- Posting keluar tidak berubah mekanismenya (flush cursor per
  thread diskusi yang tertaut ke chat), ditambah satu sumber:
  pesan report berpenanda final milik moderator diskusi yang
  tertaut ke chat itu.

## 6. Bootstrap sesi Muse (deliverable dokumentasi)

`docs/muse-bootstrap.md` berisi, per divisi yang terdaftar:

- Teks instruksi permanen untuk ditempel sekali ke sesi Muse
  akun itu: persona divisi (dirujuk dari IDENTITY/SOUL repo),
  protokol loop persisnya:
  `discussion_wait` → bila `your_turn`: baca transkrip →
  `discussion_speak` satu pendapat → ulangi; bila
  `task_assigned`: kerjakan → `task_update`; bila
  `review_requested` (khusus moderator): nilai → laporan atau
  revisi; bila `timeout`: panggil lagi.
- Cara memasang MCP Noir di sesi Muse itu beserta token
  divisinya, dan aturan main yang tidak bisa ditawar (satu aksi
  per panggilan, jangan mengarang fakta di luar data yang
  diminta, approval Bos untuk empat hal terkunci, jangan
  memposting atas nama divisi lain).

Dokumen ini adalah kontrak perilaku sisi Muse; server tetap
menegakkan semua aturan di sisinya sendiri (giliran, scope,
kepemilikan task), sehingga sesi yang menyimpang paling jauh
menghasilkan error tool, bukan kerusakan state.

## Contoh alur utuh (kasus owner)

1. Owner di grup khusus: "hari ini rencana update apa di Instagram?"
2. Gateway membuka diskusi eksternal: planner memilih, misalnya,
   Research + Marketing + Product (moderator) dari akun terdaftar.
3. `discussion_wait` ketiga akun mengembalikan prompt ronde 1
   saat giliran masing-masing tiba; tiap Muse meneliti konteks
   akunnya dan `discussion_speak`. Ronde 2 = kritik.
4. Moderator (Product) menyimpulkan: "hari ini update: riset
   topping 3 tren (Research), draft 1 konten (Marketing)…",
   `task_owner=marketing`, task terbuat.
5. Gateway memposting giliran, kesimpulan, dan task ke grup
   sepanjang jalan.
6. Muse Marketing menerima `task_assigned`, membuat draft,
   lalu `task_update` selesai dengan result berisi hasil draft.
7. Moderator menerima `review_requested`, menilai terhadap brief:
   cukup → `report_to_boss` → final terposting ke grup. Owner
   tidak pernah mem-prompt satu pun agent secara manual.

## Penanganan kesalahan

| Kasus | Perilaku |
|---|---|
| Dua `discussion_wait` bersamaan untuk divisi yang sama | Yang kedua langsung error `already_waiting`; yang pertama tidak terganggu |
| `discussion_speak` di luar giliran / diskusi tidak diikuti | Error tool dengan alasan; transkrip tidak berubah |
| Akun Muse mati di tengah diskusi | Diskusi menunggu (tidak ada timeout v1); terlihat macet di dashboard, Bos menutup manual seperti sekarang |
| Server restart saat wait menggantung | Koneksi putus; klien Muse memanggil lagi setelah error jaringan. State diskusi/task persisten di SQLite; cursor Telegram persisten di kv |
| Token divisi mencoba `decide_approval`, wake/kill divisi lain, atau tool di luar daftar divisinya | Tidak terdaftar untuk scope itu (`tools/list` menyembunyikan) dan handler menolak bila dipanggil paksa — pola yang sama dengan pagar bos-only yang sudah ada |
| Brief dari grup khusus saat sudah 3 diskusi terbuka | Penolakan `start` yang sudah ada; gateway membalas alasannya ke grup |
| `task_update` oleh bukan pemilik | Ditolak aturan `tasks.update` yang sudah ada |

## Keamanan

- Token divisi adalah kredensial penuh atas nama divisinya di
  MCP: bocor = orang lain bisa bicara dan menutup task atas nama
  divisi itu. Perlakuannya sama dengan token manajer: hash saja
  di config lokal, nilai asli hanya di perangkat pemilik akun
  Muse, tidak pernah masuk repo/chat/log (audit tidak mencatat
  argumen `body` mentah di luar pola yang sudah ada).
- Scope divisi tidak mendapat jalan baru menuju empat hal
  terkunci: tidak ada tool approval/kill/topup/wake di daftarnya,
  dan `run_command`/eksekusi tetap milik jalur internal.
- Telegram tetap tidak bisa memutuskan approval — pesan grup
  adalah pemicu kerja, bukan otorisasi keputusan.
- Semua aksi eksternal masuk audit append-only dengan aktor =
  divisi token (mis. `research`), dapat dibedakan dari lane
  internal dan dari bos/manajer.

## Strategi pengujian

1. **Auth/scope** (`tests/test_telegram.py` sejawat —
   file baru `tests/test_muse_discussion.py`): token divisi
   dikenali scope-nya; REST menolaknya; `tools/list` divisi hanya
   berisi tool divisinya; speak dengan token divisi yang salah
   ditolak.
2. **Planner eksternal**: kandidat dari akun terdaftar (bukan
   `active_v1`); topik Instagram memilih riset+marketing bukan
   finance; moderator product bila terdaftar, selain itu skor
   tertinggi; maks 4 peserta.
3. **`discussion_wait`**: diblokir sampai giliran tiba (thread
   uji), timeout pendek kembali `timeout`, waiter kedua ditolak
   `already_waiting`, `task_assigned` muncul untuk pemilik.
4. **E2E klien palsu**: tiga klien HTTP berperan sebagai tiga
   divisi Muse (token masing-masing) menjalankan loop
   wait→speak→conclude→task_update→review→report sampai tuntas
   terhadap server uji; gateway Telegram palsu memverifikasi
   posting pembuka, giliran, kesimpulan, hasil task, dan final.
   Jalur internal (brief_company untuk lane) diregresi oleh
   suite yang sudah ada tanpa perubahan ekspektasi.
5. **Full suite** tetap hijau; migrasi `external_mode` diuji pada
   DB lama (skema tanpa kolom) mengikuti pola uji migrasi
   approvals yang sudah ada.

## Di luar scope dan keputusan tertunda

- Discord, auto-timeout diskusi, push-wake ke Muse, integrasi
  Muse4AI, perluasan peserta >4 per diskusi, partisipasi lane
  internal dalam diskusi eksternal.
- Jumlah akun Muse yang bisa ditambahkan tidak dibatasi desain
  ini (cukup entri token + prompt bootstrap); yang dibatasi
  hanya peserta per diskusi.
- Biaya turn polling saat standby (bagian 2) diterima sebagai
  harga model loop-sendiri; evaluasi ulang setelah pemakaian
  nyata.
