# Telegram Noir Company

Grup Telegram khusus perusahaan adalah kanal kedua Bos selain dashboard
web: Bos memberi perintah, kepala divisi berdiskusi dan bekerja, bot
memposting jalannya diskusi ke grup yang sama.

Prinsipnya sengaja sempit:

- **Hanya perintah eksplisit yang memicu kerja.** Pesan biasa di grup
  diabaikan bot (tidak membakar budget LLM untuk obrolan).
- **Hanya grup dan user yang terdaftar** yang dilayani. Chat/user lain
  diabaikan diam-diam dan dicatat di audit sebagai `telegram_ignored`.
- **Approval dan kill switch tidak bisa dari Telegram.** Posting di
  grup hanya melaporkan status; keputusan tetap di dashboard dengan
  token Bos.

## Perintah

| Perintah | Efek |
|---|---|
| `/brief <teks>` | Brief ke perusahaan: peserta dipilih adaptif dari divisi aktif, diskusi proposal → kritik, kesimpulan wajib jadi task, moderator me-review hasil (maks 1x revisi) — sama seperti `brief_company` |
| `/task <divisi\|nama kepala> <teks>` | Task langsung ke satu kepala divisi (divisi dibangunkan). Contoh: `/task research riset tren AI`, `/task Sinta riset tren AI` |
| `/status` | Ringkasan: diskusi terbuka, approval menunggu, kill switch |
| `/help` | Daftar perintah |

Di grup, Telegram menampilkan perintah sebagai `/brief@NamaBot` —
suffix `@NamaBot` diterima dan diabaikan.

Bot memposting ke grup: pembuka diskusi (peserta + moderator), setiap
pendapat dan kesimpulan atas nama kepala divisinya, serta task hasil
diskusi/revisi saat selesai atau gagal beserta result-nya. Detail
lengkap tetap di dashboard.

## Setup

1. **Buat bot.** Chat [@BotFather](https://t.me/BotFather) di Telegram,
   `/newbot`, ikuti panduannya, simpan token yang diberikan. Token
   adalah rahasia setara token Bos — jangan commit, jangan tempel ke
   dokumen/chat.
2. **Buat grup khusus** perusahaan, tambahkan bot ke grup. Mode privasi
   bot default cukup: bot tetap menerima pesan perintah (`/brief` dst)
   di grup.
3. **Ambil chat id dan user id.** Kirim `/status` ke bot di grup itu,
   lalu baca update terakhirnya:

   ```bash
   curl "https://api.telegram.org/bot<TOKEN>/getUpdates"
   ```

   `message.chat.id` adalah chat id grup (biasanya negatif),
   `message.from.id` adalah user id pemilik.
4. **Konfigurasi produksi** di `config.local.json` (gitignored):

   ```json
   {
     "telegram": {
       "enabled": true,
       "bot_token_env": "NC_TELEGRAM_BOT_TOKEN",
       "allowed_chat_ids": [-1001234567890],
       "owner_user_ids": [123456789],
       "poll_timeout_s": 25
     }
   }
   ```

   Di STB, taruh tokennya di `~/.config/noir-company/env` (chmod 600,
   sudah dibaca systemd sebagai EnvironmentFile untuk lane keys):

   ```text
   NC_TELEGRAM_BOT_TOKEN=<token dari BotFather>
   ```

5. **Restart & verifikasi.** `systemctl --user restart
   noir-company.service`, lalu di grup kirim `/help` — bot harus
   membalas daftar perintah. Cek tidak ada `telegram_error` berulang
   di audit.

Offset `getUpdates` dan kaitan chat→diskusi disimpan di tabel `kv`
SQLite, jadi restart tidak memutar ulang perintah lama atau
memposting ulang pesan diskusi yang sama. Ganti bot/token baru:
kosongkan dulu baris `telegram_offset` dan `telegram_links` di `kv`
supaya gateway mulai bersih.

Tanpa konfigurasi di atas, gateway tidak jalan sama sekali
(`telegram.enabled` default `false`): server lokal dan test suite
tidak butuh token Telegram apa pun.
