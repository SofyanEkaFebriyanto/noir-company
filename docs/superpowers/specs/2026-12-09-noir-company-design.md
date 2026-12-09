# Noir Company — Design Doc

Tanggal: 2026-12-09
Status: siap disetujui Sofyan (builder check selesai, 2 pertanyaan terjawab)
Pemilik: Sofyan Eka Febriyanto (Bos)

## Intent dan kenapa

Noir Company adalah perusahaan AI pribadi milik Sofyan: 18 kepala divisi
sebagai agent nyata yang otonom, saling ngobrol, dan kerja nyata untuk
membantu **semua task Sofyan**. Bukan SaaS, bukan buat dijual, bukan
multi-tenant. Kantor AI v3 tetap jalan apa adanya sebagai demo publik;
Noir Company adalah penerusnya untuk pemakaian pribadi sehari-hari.

Inspirasi konsep (dicek 9 Des 2026):

- **Grok Bot (xAI/Cursor):** teammate durable yang saling kirim pesan,
  punya job, konteks kerja, dan routine.
- **muse4ai:** karyawan AI dengan profil portabel (IDENTITY.md, SOUL.md,
  MEMORY.md, skills) yang di-brief agent lain via MCP/REST/CLI.
- **Paperclip:** org chart, budget hard-stop, heartbeat, approval gate.
- **OpenBot (CopilotKit):** semua aksi lewat gateway policy dan ditulis
  ke audit log sebelum jalan.

Keputusan Sofyan yang mengunci desain ini (9 Des 2026):

1. Agent nyata = **18 kepala divisi** saja. Anggota divisi tetap roster,
   dipanggil lewat kepalanya.
2. **Otonom penuh**: heartbeat sendiri, inisiatif tanpa nunggu perintah.
3. **Kerja nyata plus eksekusi teknis**, bukan cuma diskusi.
4. **Project baru** bernama Noir Company, bukan upgrade di dalam v3.
5. **Murni buat bantu task Sofyan**, bukan SaaS, bukan dijual.
6. **Tujuan akhir: semua task digital Sofyan pindah ke Noir Company**
   (marketing, riset, konten, dan lain-lain). V1 mulai dari divisi
   paling aktif, sisanya menyusul; cron lama tetap memegang eksekusi
   yang sudah teruji sampai diambil alih satu-satu atas kata Sofyan,
   tidak ada tabrakan atau kerja dobel.
7. **Akses UI/API: company.noirstudio.web.id** lewat tunnel, wajib
   token. Bukan Tailscale-only.

## Goals

- 18 kepala divisi hidup 24/7: punya identitas, memory, dan konteks
  kerja yang awet antar sesi.
- Kepala divisi bisa saling kirim pesan, delegasi, dan diskusi tanpa
  lewat Bos; Bos bisa melihat semua thread dan nimbrung kapan saja.
- Kepala divisi inisiatif kerja sesuai goal divisi dan task Sofyan:
  riset, draft, laporan, sampai eksekusi teknis ter-audit.
- Jangka panjang, semua task digital Sofyan (marketing, riset, konten,
  finance, proyek) tinggal di Noir Company. V1 mengaktifkan lima divisi
  duluan: marketing, finance, engineering, research, product. Divisi
  lain seed ringan dan dibangunkan saat kerjaannya datang.
- Muse milik Sofyan (lebih dari satu) bisa jadi manajer yang nge-brief
  Noir Company lewat API/MCP resmi.
- Semua aksi tercatat, semua biaya terkendali, Bos selalu bisa
  menghentikan siapa pun kapan pun.

## Non-goals

- SaaS, multi-tenant, billing, onboarding customer. Tidak ada.
- Automasi akun Muse (menyetir sesi login, pooling akun). Tidak ada,
  ini batas ToS yang menentukan desain (lihat Constraints).
- Menggantikan UI publik Kantor AI v3. v3 tidak disentuh.
- Agent nyata di luar 18 kepala divisi pada v1.
- UI pixel-art kantor pada v1 (fungsional dulu; visual menyusul kalau
  Sofyan minta).

## Anti-goals (gagal walau teknis jalan)

- Token boncos: agent ngobrol berputar tanpa hasil kerja.
- Spam: laporan dan pesan membanjiri Bos sampai tidak dibaca.
- Aksi keluar (kirim, posting, bayar, hapus) tanpa persetujuan Bos.
- Mengerjakan ujian/PKL/sekolah Sofyan menggantikan dia (lihat
  guardrail di bawah).
- Membocorkan IP rumah Sofyan atau kredensial ke mana pun.

## Constraints

### ToS-safe multi-Muse (batas keras)

Bagian muse4ai yang berisiko adalah menyetir sesi Muse yang sedang
login secara programatik dan pooling banyak akun untuk melipatgandakan
limit; lisensinya juga melarang pemakaian komersial. Noir Company
membalik polanya:

- Karyawan (18 kepala divisi) otaknya lane LLM yang dikontrol Sofyan
  sendiri (9Router, endpoint OpenAI-compatible).
- Muse milik Sofyan berperan sebagai **manajer**: nge-brief, membaca
  laporan, menyetujui, lewat API/MCP Noir Company. Itu Sofyan memakai
  Muse sebagai dirinya sendiri melalui antarmuka resminya.
- Tidak ada kredensial akun Muse disimpan, tidak ada sesi Muse
  digerakkan program.

### Budget dan lane LLM

- Lane aktif saat ini `agnes/agnes-3.0-flash` via 9Router: concurrent
  limit 1, gampang 429. Semua panggilan LLM wajib lewat satu antrian
  global dengan prioritas dan backoff.
- Budget hard-stop per agent per hari (panggilan LLM dan pesan terkirim),
  maks giliran per thread, dan cap global harian. Jatah habis = agent
  tidur sampai reset 07:00 WIB atau dibangunkan Bos.
- Angka default adalah panggilan Noir (lihat Budget), bisa diubah Bos
  kapan saja lewat config, bukan hardcode.

### Approval gate (4 kind terkunci, warisan Kantor v3)

UANG, KIRIM KELUAR, HAPUS, DATA PELANGGAN. Berlaku untuk semua agent,
termasuk permintaan antar agent. Tanpa persetujuan Bos, aksi tidak
jalan. Approval kedaluwarsa = otomatis ditolak.

### Guardrail khusus Sofyan (POLICY.md perusahaan)

Diinjeksi ke konteks setiap kepala divisi, tidak bisa ditawar agent:

- PKL/sekolah mode mentor-only: boleh menjelaskan dan bantu debug,
  tidak generate code untuk ditempel, tidak mengerjakan ujian/UKK,
  tidak commit/push atas nama Sofyan untuk tugas sekolah.
- Publish gate: konten publik hanya terbit setelah approve eksplisit
  Sofyan (cron yang sudah dia setujui tetap jalan di luar Noir Company).
- Produksi motion-video berhenti total (perintah 23 Okt 2026), tidak
  dihidupkan lagi oleh agent mana pun.
- Finance: edukasi dan berita saja, tidak ada sinyal beli/jual, tidak
  eksekusi order.
- Mass-farming akun dilarang. Intel provider dan satu akun legit saja.
- Trafik scan/pentest wajib lewat proxy/WARP; IP rumah tidak boleh
  terdeteksi target.
- Kredensial tidak pernah ditulis ke memory, log, atau pesan antar agent.

### Hardware dan runtime

- Dev dan jalan pertama di VM ini; target deploy berikutnya STB
  (1,8 GB RAM, eMMC sempit) atau VPS. Desain wajib ringan: satu proses,
  tanpa dependensi berat, storage file lokal.
- VM bisa ke-replace/reboot: state harus awet di disk (SQLite + file
  profil), proses harus bisa start ulang bersih dan melanjutkan antrian
  tanpa dobel eksekusi.

## Approaches yang dipertimbangkan

1. **Evolusi Kantor AI v3 di tempat.** Ditolak Sofyan: dia minta project
   baru. Selain itu v3 adalah demo publik yang tidak boleh diganggu.
2. **Adopsi Paperclip sebagai runtime.** Matang (org chart, budget,
   heartbeat, approval), tapi Node 24 + Postgres berat untuk STB,
   persona dan pola dispatcher Sofyan harus dimigrasi, dan fondasinya
   roadmap orang lain. Untuk pemakaian pribadi, biaya adopsinya lebih
   besar dari manfaatnya.
3. **Project baru Noir Company, runtime sendiri ringan (dipilih).**
   Python stdlib-first + SQLite, profil agent sebagai folder markdown,
   bus pesan + heartbeat + budget + audit dibangun sesuai kebutuhan
   Sofyan persis. Semua konsep bagus dari Grok Bot/muse4ai/Paperclip/
   OpenBot diambil polanya, bukan kodenya.

## Arsitektur

Satu proses server `noir-company` (Python 3, stdlib-first) berisi:

```
noir-company/
  server.py            # HTTP API + UI statis + MCP endpoint
  core/
    profiles.py        # baca/tulis folder profil agent
    bus.py             # thread + pesan antar agent
    heartbeat.py       # scheduler tick per agent
    llm.py             # antrian global ke 9Router + backoff + budget
    tasks.py           # task board + delegasi
    tools.py           # registry tool + tier risiko + eksekusi
    approvals.py       # 4 kind terkunci
    audit.py           # audit log append-only
    policy.py          # POLICY.md -> konteks agent
  agents/
    engineering/
      IDENTITY.md  SOUL.md  MEMORY.md  agent.json  skills/
    marketing/  design/  ... (18 divisi)
  data/
    noir-company.db    # SQLite: pesan, task, audit, budget, approval
  static/              # UI dashboard
  POLICY.md            # guardrail perusahaan
  config.json          # lane LLM, budget default, jam tenang, port
```

### Profil agent (pola muse4ai)

Tiap kepala divisi satu folder `agents/<divisi>/`:

- `IDENTITY.md` — nama, jabatan, divisi, tanggung jawab, gaya bicara.
- `SOUL.md` — karakter, nilai, cara mengambil keputusan.
- `MEMORY.md` — memory awet milik agent itu; agent boleh menulis
  ringkasan belajarannya sendiri (lewat tool terkontrol, ter-audit).
- `skills/*.md` — prosedur kerja divisi (mis. checklist riset konten).
- `agent.json` — config mesin: interval heartbeat, budget harian,
  tool yang diizinkan, status aktif/tidur.

Seed awal: 18 divisi dari divisions.json Kantor v3 (engineering,
specialized, marketing, design, gis, sales, security, testing,
academic, finance, game-development, paid-media, product,
project-management, spatial-computing, support, healthcare, research).
Identitas kepala divisi di-seed dari persona roster v3 yang paling cocok
per divisi, lalu jadi file yang bisa diedit Sofyan. (Panggilan Noir:
nama kepala divisi dibuat sebagai persona baru, bukan memakai nama
orang asli.) Kedalaman seed mengikuti beban kerja v1: divisi yang aktif
kerja di v1 dapat IDENTITY/SOUL/skills yang utuh; divisi lain seed
ringan dulu dan diperdalam saat mulai dipakai, supaya tidak membuang
scope menulis 18 persona lengkap yang belum tentu kerja.

### Bus pesan antar agent (pola Grok Bot)

- Tabel `threads` dan `messages` di SQLite. Jenis pesan: `chat`,
  `task`, `report`, `approval_request`, `system`.
- Tiap agent punya inbox (pesan belum dibaca yang ditujukan ke dia).
- Mengirim pesan ke agent lain = membangunkan dia (enqueue tick),
  tunduk budget penerima dan pengirim.
- Thread punya maks giliran (default 12 pesan bolak-balik); lewat itu
  thread ditutup sistem dan diringkas ke laporan, bukan lanjut ngobrol.
- Bos bisa membaca semua thread di UI dan nimbrung sebagai peserta;
  pesan Bos prioritas tertinggi dan membangunkan semua peserta thread.

### Heartbeat dan otonomi

- Tiap agent tick berkala (default tiap 2 jam, digeser antar agent biar
  tidak serempak), plus tick karena dibangunkan pesan/task. Tick karena
  dibangunkan adalah jalur utama kerja; tick rutin hanya untuk inisiatif
  dan cek berkala. Hitungannya: 18 agent x sekitar 8 tick rutin/hari =
  kurang lebih 144 panggilan, menyisakan ruang budget untuk kerja nyata
  di lane concurrency-1.
- Jam tenang mengikuti ritme kantor v3: malam dan weekend interval
  melambat (default 6 jam), kecuali dibangunkan Bos atau approval.
- Satu kali bangun = **loop terbatas maks 8 langkah**. Tiap langkah satu
  panggilan LLM dengan konteks: IDENTITY + SOUL + MEMORY (dipotong
  seperlunya) + POLICY + inbox belum dibaca + task aktif miliknya + sisa
  budget + hasil langkah sebelumnya. Agent menjawab dengan **aksi
  terstruktur** (JSON tervalidasi), salah satu dari: kirim pesan,
  buat/ambil task, jalankan tool, tulis laporan, update memory, atau
  tidur (mengakhiri loop). Setiap panggilan LLM dalam loop memotong
  budget, jadi loop panjang = jatah hari itu cepat habis; agent wajib
  memilih tidur saat tidak ada kemajuan.
- Output tidak valid = dicatat di audit, agent tidur, tidak ada retry
  membabi buta (maks 1 retry format).
- Anti-loop: agent tidak bisa membangunkan dirinya sendiri; rantai
  bangun-membangunkan dibatasi kedalaman dan budget kedua pihak.

### Antrian LLM dan budget (pola Paperclip)

- Satu antrian global ke 9Router, concurrency default 1 (sesuai lane
  agnes), prioritas: Bos > approval > task aktif > heartbeat rutin.
  Lane utama dan daftar lane cadangan bisa diatur di config; kalau lane
  utama 429 beruntun, antrian pindah ke cadangan berikutnya kalau ada,
  kalau tidak ada tick ditunda dengan backoff.
- 429/timeout: backoff eksponensial, tick ditunda, bukan dibuang;
  kegagalan beruntun membuat agent tidur lebih lama.
- Budget per agent per hari, default panggilan Noir: 40 panggilan LLM,
  30 pesan terkirim. Cap global: 400 panggilan LLM/hari. Reset 07:00
  WIB. Bos bisa top-up atau membangunkan agent tertentu kapan saja.
- Setiap panggilan LLM mencatat token masuk/keluar kalau lane
  melaporkannya; meter budget tampil di UI.

### Task dan kerja nyata

- Tabel `tasks`: judul, deskripsi, pemilik (kepala divisi), pembuat
  (Bos/agent/Muse manajer), status (baru, jalan, menunggu approval,
  selesai, gagal), goal terkait, hasil/laporan.
- Kepala divisi boleh membuat task untuk dirinya dan mendelegasikan ke
  kepala lain lewat pesan jenis `task`.
- Laporan selesai masuk inbox Bos dan ringkasan harian (digest pagi,
  menyambung pola daily feed 07:00 yang sudah ada).
- Task yang menyentuh 4 kind terkunci wajib berhenti di approval
  sebelum langkah itu jalan.

### Tool dan eksekusi teknis (pola OpenBot)

Registry tool dengan tier risiko; setiap pemanggilan ditulis ke audit
log **sebelum** dieksekusi, lengkap dengan agent, argumen, dan hasil:

- **Tier baca** (bebas): baca file di root yang diizinkan, fetch URL
  publik, cari di memory perusahaan.
- **Tier tulis** (ter-audit, folder terbatas): tulis/edit file di folder
  kerja perusahaan dan folder proyek yang didaftarkan Bos. Satu folder
  proyek hanya boleh ditulis satu agent pada satu waktu (lock per folder).
- **Tier eksekusi** (allowlist): jalankan perintah dari daftar yang
  disetujui Bos, cwd di sandbox perusahaan, timeout keras, output
  dipotong. Perintah di luar allowlist = approval request otomatis.

Batas filesystem v1 (panggilan Noir): eksekusi hanya di VM ini, sebagai
user server, di dalam root allowlist (folder perusahaan + folder proyek
yang didaftarkan Bos di config). Daftar tolak eksplisit yang tidak pernah
bisa dibaca agent, apa pun tier-nya: file kredensial dan token
(`*credentials*`, `*.env*`, `*secret*`, `*token*`), `~/.ssh/`, folder
konektor dan Secure Vault, dan file config server Noir Company sendiri.
Ini menutup jalur kredensial bocor ke konteks LLM. Eksekusi di laptop/STB
via SSH adalah fase lanjut dan butuh persetujuan Bos terpisah.
- **Tier keluar** (selalu approval): kirim pesan/email ke pihak luar,
  posting publik, pembayaran, hapus data, ubah DNS/config produksi.

Kill switch: global (semua agent tidur, eksekusi berhenti) dan per
agent, dari UI dan API. Agent yang di-kill tidak bisa dibangunkan
agent lain, hanya Bos.

### Approval

- Tabel `approvals` dengan 4 kind terkunci, judul, detail, agent
  peminta, task terkait, status, kedaluwarsa (default 24 jam).
- UI approval dengan rekomendasi agent peminta (pola Lembur.id yang
  sudah dipakai di v3). Keputusan Bos membangunkan agent peminta.
- Notifikasi ke Bos v1: UI + digest. Kanal chat (WhatsApp) fase lanjut.

### UI dashboard

Fungsional dulu, satu halaman statis dari server yang sama:

- Org chart 18 kepala divisi + status (bangun/tidur/budget habis),
  meter budget per agent.
- Thread viewer: semua obrolan antar agent, Bos bisa nimbrung.
- Task board per status, klik untuk detail dan laporan.
- Approval queue dengan tombol setuju/tolak.
- Audit log terbaru, kill switch global dan per agent.

Akses UI dan API wajib token (header), karena server ini bisa
mengeksekusi perintah. Tidak ada endpoint publik tanpa auth. (Pelajaran
P0 noir-brain: jangan ulangi.) Tiga lingkup token:

- **Token Bos**: hanya di sesi UI Sofyan. Satu-satunya yang bisa
  `decide_approval`, kill switch, dan ubah config/budget.
- **Token manajer**: untuk Muse milik Sofyan dan Noir. Boleh brief,
  baca thread/task/laporan, lihat status. Tidak bisa menyetujui
  approval, jadi gerbang approval tidak bisa dilewati LLM mana pun.
- **Agent internal**: tanpa token, berjalan di dalam proses server,
  semua aksinya lewat registry tool dan audit.

UI dan API diekspos di **company.noirstudio.web.id** lewat tunnel
Cloudflare (CNAME proxied, pola yang sama dengan proyek Sofyan lain),
dengan token wajib di semua endpoint dan rate limit di server. Keputusan
approval v1 hanya di UI oleh Bos. Noir mengecek antrian
approval berkala dan mengingatkan Bos di chat dengan ringkasan dan
tautan, tapi tidak memutuskan atas nama Bos. Digest pagi dikirim Noir
ke chat dan tampil di UI; sumber goal v1 adalah entri manual di UI,
sinkronisasi goal Muse menyusul di Fase 3.

### Antarmuka manajer MCP/REST (pola muse4ai, dibalik)

Endpoint MCP (JSON-RPC over HTTP, auth token) + REST setara, supaya
Muse milik Sofyan dan Noir bisa mengelola perusahaan:

- `company_status` — ringkasan agent, budget, task, approval menunggu.
- `list_agents`, `agent_profile` — siapa saja dan profilnya.
- `brief_agent` — kirim brief/task ke kepala divisi tertentu.
- `read_thread`, `list_tasks`, `task_report` — pantau kerja.
- `decide_approval` — setuju/tolak (hanya token Bos, tidak tersedia
  untuk token manajer).

Ini satu-satunya jalur Muse lain masuk; tidak ada automasi sesi.

## Urutan bangun (fase)

Urutan adalah soal keamanan, bukan pemotongan scope: semua yang dipilih
Sofyan masuk, saklar eksekusi dinyalakan setelah remnya terbukti.

- **Fase 0 — Fondasi hidup:** profil 18 kepala, bus pesan, heartbeat,
  antrian LLM + budget hard-stop, audit log, UI baca (org chart,
  thread, budget). Agent bisa ngobrol dan lapor, belum kerja keluar.
- **Fase 1 — Kerja dengan pagar:** task board, delegasi antar kepala,
  tool tier baca/tulis, approval queue, digest harian ke Bos.
- **Fase 2 — Eksekusi teknis:** tool tier eksekusi allowlist + sandbox,
  tier keluar selalu approval, kill switch teruji.
- **Fase 3 — Manajer Muse:** endpoint MCP/REST, integrasi task harian
  Sofyan (goal sync, digest menyatu dengan briefing pagi).

## Yang diputuskan Noir (koreksi kalau tidak sreg)

- Stack Python stdlib-first + SQLite, satu proses, port default 8096.
- Budget default 40 panggilan LLM/agent/hari, cap global 400, reset
  07:00 WIB, maks 12 giliran per thread, maks 8 langkah per bangun,
  heartbeat rutin 2 jam (6 jam saat jam tenang).
- Nama dan persona kepala divisi di-seed dari roster v3, file-nya milik
  Sofyan untuk diedit.
- UI fungsional dulu, tanpa pixel-art di v1.
- Repo GitHub `SofyanEkaFebriyanto/noir-company` dibuat setelah design
  doc disetujui; sampai itu kerja lokal di `~/workspace/noir-company`.

## Yang diserahkan ke builder (plan)

Detail skema SQLite, format persis aksi terstruktur agent, daftar
allowlist perintah awal, pemotongan konteks MEMORY, dan test untuk
budget/anti-loop/approval. Semua harus tercakup di implementation plan
dengan test yang membuktikan remnya bekerja sebelum eksekusi menyala.
