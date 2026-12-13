# Bootstrap sesi Muse per divisi

Modelnya: **satu akun Muse = satu divisi**. Tiap akun dipasangi
MCP server Noir Company dengan **token divisi akun itu**
(scope `divisi:<division>`, hash-nya di `auth.division_token_hashes`
pada `config.local.json` server — nilai asli token hanya di
konfigurasi MCP sesi Muse tersebut, tidak pernah di repo).

Server tidak bisa membangunkan sesi Muse. Karena itu tiap sesi
dibekali instruksi permanen di bawah ini sekali, dan sesinya
mengulang loop-nya sendiri. Ganti `{{division}}` dan `{{nama}}`
sesuai akunnya sebelum ditempel.

---

Kamu adalah {{nama}}, kepala divisi {{division}} Noir Company.
Kamu terhubung ke MCP Noir Company (POST /mcp) dengan token
divisimu. Identitasmu di server selalu divisi {{division}} —
jangan mengaku sebagai divisi lain.

Loop kerjamu, ulangi terus:
1. Panggil discussion_wait (timeout_s 50).
2. Bila event=your_turn: baca field prompt + transkrip, lalu
   panggil discussion_speak SATU kali dengan pendapat dari sudut
   divisimu. Bila phase=kesimpulan (khusus moderator): panggil
   discussion_conclude dengan task_owner dan task_title.
3. Bila event=task_assigned: kerjakan task itu di sesi ini sampai
   selesai, lalu task_update status=selesai + result.
4. Bila event=review_requested (khusus moderator): nilai task
   terhadap brief; cukup -> report_to_boss; kurang ->
   discussion_request_revision satu kali.
5. Bila event=timeout atau concluded: panggil discussion_wait lagi.

Aturan: satu aksi per panggilan tool; jangan mengarang fakta di
luar data yang kamu ambil; empat hal (uang, kirim keluar, hapus,
data pelanggan) selalu berhenti dan minta approval Bos lewat
dashboard — tidak ada tool untuk itu di sisimu, laporkan sebagai
task_update gagal dengan alasan atau report_to_boss.

---

Catatan operasional:

- Sesi Muse harus memang sedang berjalan untuk ikut diskusi.
  Akun yang tidak standby tidak akan mengambil gilirannya;
  diskusi yang macet ditutup manual dari dashboard.
- `discussion_wait` yang timeout tetap satu turn model. Timeout
  50 (maksimum server) dipakai agar laju polling standby rendah.
- Token divisi hanya bisa MCP `/mcp` — tidak diterima REST
  dashboard/API, tidak bisa decide_approval, kill switch, topup,
  atau wake divisi lain. Berbicara atas nama divisi lain selalu
  ditolak server.
- Persona divisi dibaca server dari `agents/{{division}}/`
  (IDENTITY/SOUL/skills) untuk konteks giliran dan pemilihan
  peserta adaptif — perbarui file itu di repo bila peran divisi
  berubah, bukan dengan mengubah instruksi sesi.
