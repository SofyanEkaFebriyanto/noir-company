# Noir Company — Design

Dokumentasi sistem visual dashboard (`static/`), ditulis dari implementasi
yang ada. Acuan untuk setiap perubahan UI: pertahankan dunia visual ini,
perbaiki mekaniknya. Refinement, bukan redesign.

## Mode & pembaca

- **Operate.** Satu operator (Bos) memantau 18 kepala divisi, task board,
  approval, dan audit. Keberhasilan = status terbaca sekilas, aksi jelas,
  tidak ada kejutan. Bukan landing page, bukan demo publik.
- **Bahasa UI:** Indonesia (`lang="id"`), sentence case.

## Dunia visual

Ruang operasi hitam-putih: permukaan hitam datar berjenjang, border tipis,
aksen utama biru. Semantik dipakai hanya untuk status: hijau=bangun/
sukses, ungu=menunggu keputusan, merah=bahaya/dimatikan. Tidak ada
gradient, tidak ada glass, tidak ada glow. Palet ini menggantikan aksen
emas lama atas keputusan pemilik (2026-12-14); emas dan amber tidak lagi
dipakai di `static/`.

## Token (`static/style.css` `:root`)

Token berlapis tiga: primitif (`--gray-*`, `--blue-*`, `--green-*`,
`--purple-*`, `--red-*`) → semantik (`--bg`, `--surface*`, `--text`,
`--muted`, `--accent*`, `--success`, `--waiting`, `--danger`) → komponen
(`--btn-primary-bg`, `--card-bg`, `--card-border`).

| Token | Nilai | Pakai |
|---|---|---|
| `--bg` | `#0b0b0e` | latar halaman |
| `--surface` | `#141419` | kartu, header, panel |
| `--surface-2` | `#1d1d24` | tombol sekunder, pesan masuk |
| `--surface-3` | `#262630` | track budget bar |
| `--border` | `#2f2f3d` | semua border 1px |
| `--border-strong` | `#454556` | hover, scrollbar |
| `--text` | `#f4f4f6` | teks utama |
| `--muted` | `#a7a7b5` | teks sekunder (≥4.5:1 di semua surface) |
| `--accent` | `#2563eb` | aksen tunggal: CTA utama, fokus, nav aktif |
| `--accent-text` | `#79aaff` | teks/links biru di atas gelap |
| `--success` | `#4cc38a` | bangun, task selesai, Setuju |
| `--waiting` | `#b79cff` | approval menunggu, budget rendah |
| `--danger` | `#ff6363` | kill switch, dimatikan, Tolak |

Radius bertingkat menurut peran: kontrol `--radius` 6px, kartu
`--radius-card` 10px, panel login `--radius-panel` 12px. Type: sans sistem
satu keluarga untuk teks, mono sistem untuk ID, waktu, kode, dan angka
penting. Semua angka tabular-nums. Spacing skala 4/8/12/16/24.

## Aturan komponen

- **Satu aksen per viewport.** Biru hanya untuk CTA utama, fokus, dan
  status aktif. Hijau/ungu/merah adalah sinyal status yang berbeda
  (sukses, menunggu, bahaya), bukan aksen dekoratif kedua. Isi budget bar
  memakai abu netral; ungu hanya saat budget rendah, merah saat habis.
- **Tidak ada border tebal berwarna di sisi kartu.** Kartu aktif v1
  dibedakan dengan tint `--surface-2` + border biru redup + chip teks
  "Aktif v1". Pesan Bos dibedakan dengan tint biru + border biru redup
  penuh. Status selalu teks + titik, tidak warna saja.
- **Budget bar** adalah satu-satunya "chart": progressbar ARIA
  (`role="progressbar"` + valuenow) dengan teks persen tabular.
  Tidak ada animasi lebar (render ulang tiap 15 detik).
- **Destructive tidak pernah diam-diam:** kill switch, approval, tutup
  diskusi, matikan agent selalu lewat `confirm()` dengan kalimat
  konsekuensi. Tombol destruktif selalu berbusana danger, terpisah dari
  tombol bangun/approve.
- **Shell operator:** sidebar navigasi (strip horizontal di ponsel,
  kolom 232px di ≥1024px) dengan penanda `aria-current`; strip ringkasan
  dengan sel "Menunggu keputusan" memimpin; urutan section mengikuti
  urgensi (approval sebelum roster agent).
- **Teks task panjang di-clamp:** deskripsi task 3 baris dan hasil
  4 baris dengan tombol "Selengkapnya"/"Ciutkan" per blok (keadaan
  dipertahankan antar auto-refresh). Kolom Selesai hanya menampilkan
  5 task terbaru; sisanya di balik tombol "Tampilkan N selesai lainnya".
- **State lengkap:** skeleton mengikuti geometri layout saat pertama
  memuat; kegagalan satu endpoint tidak mengosongkan bagian lain
  (fetch paralel + banner error dengan tombol coba lagi); tombol submit
  disabled selama request. Peserta diskusi dipilih dengan checkbox list,
  bukan `<select multiple>`.

## Interaksi & motion

Motion intensity rendah by design: transisi hanya `border-color`/
`background-color`/`color` 150ms ease-out pada hover/fokus. Tidak ada
entrance animation, tidak ada stagger — dashboard ini di-refresh dan
dibaca berulang. `prefers-reduced-motion` mematikan semua transisi
termasuk skeleton.

Fokus keyboard tidak boleh hilang saat auto-refresh: `refresh()` di
`app.js` menyimpan elemen aktif lalu memulihkannya setelah render ulang,
dan thread yang sedang dibaca tidak ditarik ke bawah kecuali Bos memang
berada di dekat dasar. Semua target sentuh minimum 44px. Ctrl/Cmd+K
memfokuskan kolom pencarian (memfilter roster agent dan daftar thread).

## Responsive (mobile-first)

Gaya dasar adalah layout ponsel; layar lebar ditumpuk lewat `min-width`.

- Ponsel: satu kolom, nav strip horizontal bisa digeser, ringkasan 2×2,
  task board 1 kolom, roster agent 1 kolom.
- ≥640px: roster dan task board 2 kolom, peserta diskusi 2 kolom.
- ≥860px: ringkasan 4 kolom, pencarian sebaris dengan aksi header.
- ≥1024px: sidebar kolom 232px menetap, goal+eksekusi berdampingan.
- ≥1150px: task board 5 kolom. ≥1280px: roster agent 3 kolom.
- `env(safe-area-inset-*)` dihormati di header/main; tidak ada scroll
  horizontal di 320px.

## Yang dilarang

- Font web baru / dependency frontend — stack tetap vanilla HTML/CSS/JS,
  nol dependency.
- Aksen dekoratif kedua di luar semantik status, gradient, emoji
  sebagai ikon status. Warna emas/amber lama tidak kembali.
- Mengubah copy label status/approval tanpa update tes & changelog.
- Memindahkan token/aspek visual tanpa memperbarui dokumen ini.

## Verifikasi visual

Aset static direferensikan berversi (`style.css?v=N`, `app.js?v=N`) di
`index.html` dan server mengirim `Cache-Control` eksplisit (HTML
`no-cache`, aset `max-age=3600`); naikkan N setiap `style.css`/`app.js`
berubah agar cache Cloudflare tidak menyajikan aset lama pasca-deploy.
Urutan deploy wajib: salin `style.css`/`app.js` ke STB lebih dulu,
baru `index.html` — kalau tidak, request yang datang di tengah
ekstraksi tar bisa membuat Cloudflare meng-cache pasangan HTML/aset
yang tidak cocok selama berjam-jam.

Screenshot lokal (server mock + token tes sendiri, bukan produksi):
desktop 1440×900 dan mobile 390×844 untuk app, plus cek
`scrollWidth - clientWidth === 0` dan console error kosong. Terakhir
diverifikasi 2026-12-14 bersama redesign shell operator di `static/`.
