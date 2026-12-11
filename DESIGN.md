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

Ruang operasi gelap hangat: permukaan cokelat-hitam datar, border tipis,
satu aksen emas identitas Sofyan. Tidak ada gradient, tidak ada glass,
tidak ada glow. Warna fungsional hanya untuk status (kuning siaga=amber,
merah=bahaya/dimatikan, emas=bangun/aktif).

## Token (`static/style.css` `:root`)

| Token | Nilai | Pakai |
|---|---|---|
| `--bg` | `#14110b` | latar halaman, track bar |
| `--surface` | `#1c1811` | kartu, header, panel |
| `--surface-2` | `#241e14` | tombol, kartu aktif v1 |
| `--border` | `#38301f` | semua border 1px |
| `--text` | `#f0e9da` | teks utama |
| `--muted` | `#b3a888` | teks sekunder (≥4.5:1 di `--bg`) |
| `--gold` | `#e8b84b` | aksen tunggal: tombol utama, fokus, status bangun |
| `--gold-dim` | `#8a6d2a` | border hover, kartu aktif, pesan Bos |
| `--gold-track` | `rgb(232 184 75 / .14)` | track budget bar |
| `--red` / `--amber` / `--green` | `#e05d4f` / `#e09a3c` / `#7fb069` | danger, approval, sukses |

Radius bertingkat menurut peran: kontrol `--radius` 6px, kartu
`--radius-card` 10px, panel login `--radius-panel` 12px. Type: system sans
satu keluarga, 20/16/15px heading, tabular-nums untuk angka (clock,
antrian, budget, audit, hitung task).

## Aturan komponen

- **Satu aksen per viewport.** Emas hanya untuk CTA utama, fokus, status
  aktif/bangun. Approval memakai amber karena itu sinyal berbeda
  (keputusan menunggu), bukan aksen kedua yang bersaing.
- **Tidak ada border tebal berwarna di sisi kartu.** Kartu aktif v1
  dibedakan dengan tint `--surface-2` + border `--gold-dim` + dot emas
  pada nama. Pesan Bos dibedakan dengan border `--gold-dim` 1px penuh.
- **Budget bar** adalah satu-satunya "chart": progressbar ARIA
  (`role="progressbar"` + valuenow), track emas transparan, isi emas.
  Tidak ada animasi lebar (render ulang tiap 15 detik).
- **Status selalu teks**, tidak warna saja (`Tidur`, `Bangun, lagi kerja`,
  `Budget habis hari ini`, `Dimatikan Bos`).
- **Destructive tidak pernah diam-diam:** kill switch, approval, tutup
  diskusi, matikan agent selalu lewat `confirm()` dengan kalimat
  konsekuensi.

## Interaksi & motion

Motion intensity rendah by design: transisi hanya `border-color`/
`background-color`/`color` 150ms ease-out pada hover/fokus. Tidak ada
entrance animation, tidak ada stagger — dashboard ini di-refresh dan
dibaca berulang. `prefers-reduced-motion` mematikan semua transisi.

Fokus keyboard tidak boleh hilang saat auto-refresh: `refresh()` di
`app.js` menyimpan elemen aktif lalu memulihkannya setelah render ulang,
dan thread yang sedang dibaca tidak ditarik ke bawah kecuali Bos memang
berada di dekat dasar. Semua target sentuh minimum 44px.

## Responsive

- Desktop: task board 5 kolom, thread+audit berdampingan.
- ≤1100px: task board 2 kolom. ≤820px: 1 kolom, grid agent 150px+.
- ≤480px: tombol balasan full-width, padding login ringkas.
- `env(safe-area-inset-*)` dihormati di header/main; tidak ada scroll
  horizontal di 320px.

## Yang dilarang

- Font web baru / dependency frontend — stack tetap vanilla HTML/CSS/JS,
  nol dependency.
- Aksen kedua, gradient, emoji sebagai ikon status.
- Mengubah copy label status/approval tanpa update tes & changelog.
- Memindahkan token/aspek visual tanpa memperbarui dokumen ini.

## Verifikasi visual

Screenshot lokal (server mock + token audit sendiri, bukan produksi):
desktop 1280×800 dan mobile 375×812 untuk login dan app, plus cek
`scrollWidth - clientWidth === 0`. Terakhir diverifikasi 2026-12-11
bersamaan dengan perubahan a11y/responsive di `static/`.
