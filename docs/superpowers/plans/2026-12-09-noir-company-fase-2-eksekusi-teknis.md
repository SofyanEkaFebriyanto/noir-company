# Noir Company Fase 2 — Eksekusi Teknis: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agent bisa menjalankan perintah teknis nyata di sandbox perusahaan dengan allowlist Bos, dan perintah di luar allowlist hanya jalan sekali lewat approval Bos.

**Architecture:** Tool baru `run_command` di registry yang sama. Eksekusi lewat `core/executor.py`: `subprocess` tanpa shell, argv tervalidasi per perintah allowlist, cwd folder kerja divisi, env bersih tanpa kunci lane/token, rlimit CPU/memori/ukuran file, timeout keras dengan kill process group, output dipotong, audit sebelum jalan. Perintah di luar allowlist ditolak dengan instruksi `request_approval`; setelah Bos menyetujui, agent menjalankan perintah persis itu sekali dengan merujuk `approval_id` yang dikonsumsi atomik. Kill switch global/per agent membunuh proses yang sedang berjalan.

**Tech Stack:** Python 3 stdlib saja (`subprocess`, `resource`, `os.killpg`), SQLite, unittest. Tanpa dependensi baru.

**Spec:** `docs/superpowers/specs/2026-12-09-noir-company-design.md` (Tool dan eksekusi teknis, Approval, Urutan bangun Fase 2). Fondasi Fase 0 + Fase 1 + hardening final review keduanya sudah hidup di company.noirstudio.web.id.

## Global Constraints

- Python 3 stdlib saja; tidak ada pip install, tidak ada framework.
- Server produksi di STB rumah Sofyan (ruling Fase 0 menggeser bunyi spec "eksekusi hanya di VM"): eksekusi berjalan sebagai user server di STB, jadi pagarnya harus lebih ketat, bukan lebih longgar. RAM STB 1,8 GB, disk root sempit.
- Tidak ada shell: `shell=False` selalu, argv list tervalidasi. Metakarakter shell di argumen adalah teks biasa, bukan perintah.
- Env proses anak bersih: hanya `PATH` minimal, `HOME` folder kerja divisi, `LANG=C.UTF-8`. Kunci lane (`NC_LANE_*`), token Bos/manajer, dan env server lain tidak pernah diwariskan.
- Batas keras per perintah: timeout wall default 60 detik (maks 120), rlimit CPU 30 detik, memori virtual 512 MB, ukuran file tulis 10 MB, output dipotong 8000 char, stdin tertutup.
- Cwd selalu di dalam folder kerja divisi (`work/<divisi>/`) atau folder proyek terdaftar yang sedang dikunci agent itu. Argumen path yang menunjuk keluar root baca/tulis ditolak sebelum eksekusi.
- Empat kind approval tetap terkunci persis: `uang`, `kirim_keluar`, `hapus`, `data_pelanggan`. Perintah di luar allowlist tidak membuat kind baru; agent memilih kind sesuai dampak perintahnya.
- Approval perintah sekali pakai: hanya untuk agent peminta, hanya argv persis yang disetujui, dikonsumsi atomik saat eksekusi dimulai, kedaluwarsa mengikuti approval-nya.
- Kill switch global dan per agent menghentikan eksekusi yang sedang berjalan (kill process group), bukan hanya mencegah bangun berikutnya.
- Daftar tolak kredensial Fase 1 berlaku juga untuk argumen perintah.
- Audit `tool_call` sebelum eksekusi, argv lengkap tercatat (bukan content file).
- Teks UI/copy publik lewat anti-slop (mode during): tanpa em dash.
- Commit atas nama SofyanEkaFebriyanto. Deploy tar pipe mengecualikan `config.local.json`, `data/`, `agents/*/MEMORY.md`, `work/`.

## Review Focus

1. Argumen perintah menyelundupkan akses keluar sandbox: path `../`, symlink di folder kerja, flag yang menulis ke path arbitrer, script Python/Node yang membaca file kredensial di luar root. Yang terakhir tidak bisa dicegah penuh tanpa namespace; plan harus jujur soal batas ini dan memitigasi dengan env bersih + cwd + allowlist script hanya dari folder divisi. Test di Task 1/2.
2. Kunci lane atau token bocor ke proses anak lewat env, argv, atau file yang bisa dibaca script. Test di Task 1 membuktikan env anak bersih.
3. Proses menggantung, fork banyak anak, atau output raksasa: timeout membunuh seluruh process group, output terpotong, server dan divisi lain tetap responsif. Test di Task 1.
4. Approval perintah dipakai ulang, dipakai divisi lain, dipakai untuk argv berbeda, atau sudah kedaluwarsa: semuanya ditolak, dan konsumsi ganda bersamaan hanya satu yang menang. Test di Task 3.
5. Kill switch dinyalakan saat perintah berjalan: proses mati dalam hitungan detik, outcome agent mencatat dibunuh, agent tidak melanjutkan langkah berikutnya. Test di Task 4.

---

## File Structure

- Create: `core/executor.py` — sandbox runner + registry proses aktif per divisi + kill.
- Modify: `core/tools.py` — tool `run_command`, validasi allowlist/argv, jalur approval sekali pakai, folder proyek terdaftar di root baca/tulis.
- Modify: `core/db.py` — kolom `consumed_at` di approvals; `DEFAULT_CONFIG` tambah `exec` dan `project_roots`.
- Modify: `core/approvals.py` — `consume(conn, approval_id, agent, command_fingerprint)`.
- Modify: `core/heartbeat.py` — kill switch membunuh eksekusi divisi; konteks tool diperbarui lewat `core/context.py`.
- Modify: `core/context.py` — instruksi `run_command` + aturan approval perintah.
- Modify: `server.py` — status memuat allowlist eksekusi dan proses berjalan.
- Modify: `static/index.html`, `static/app.js`, `static/style.css` — panel eksekusi terakhir + allowlist.
- Create: `tests/test_executor.py`; perluas `tests/test_tools.py`, `tests/test_approvals.py`, `tests/test_e2e.py`.

Config eksekusi di `config.json` (default aman) dan bisa ditimpa `config.local.json` produksi:

```json
{
  "exec": {
    "enabled": true,
    "timeout_s": 60,
    "allowlist": ["python3", "node", "git", "ls", "cat", "head",
                  "tail", "wc", "grep", "find"]
  },
  "project_roots": []
}
```

`project_roots` adalah daftar path absolut folder proyek yang Bos daftarkan untuk dibaca/ditulis agent (lock per folder seperti shared). Kosong secara default; tidak ada folder proyek yang terbuka tanpa keputusan Bos.

---

### Task 1: Sandbox runner

**Files:**
- Create: `core/executor.py`
- Modify: `core/db.py` (`DEFAULT_CONFIG["exec"]`)
- Test: `tests/test_executor.py`

**Interfaces:**
- Produces: `executor.run(argv, cwd, timeout_s=60, division=None) -> dict` dengan kunci `exit_code`, `stdout`, `stderr`, `timed_out`, `duration_s`; env anak bersih; `preexec_fn` memasang rlimit (CPU 30, AS 512 MB, FSIZE 10 MB, NOFILE 64) dan `setsid` untuk process group sendiri; timeout membunuh group dengan SIGKILL; output gabungan dipotong 8000 char. Registry modul: `executor.active(division=None) -> list[dict]`, `executor.kill_division(division) -> int` (jumlah proses dibunuh), `executor.kill_all() -> int`. Proses yang selesai selalu keluar dari registry, termasuk saat exception.

- [ ] **Step 1: Write the failing tests**

```python
def test_env_is_clean(self):
    os.environ["NC_LANE_TEST"] = "rahasia"
    out = executor.run(
        [sys.executable, "-c",
         "import os; print(sorted(os.environ))"],
        cwd=self.tmp.name, division="engineering")
    self.assertNotIn("NC_LANE_TEST", out["stdout"])

def test_timeout_kills_process_group(self):
    out = executor.run(
        [sys.executable, "-c",
         "import subprocess,sys,time;"
         "subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
         "time.sleep(30)"],
        cwd=self.tmp.name, timeout_s=2, division="engineering")
    self.assertTrue(out["timed_out"])
    self.assertLess(out["duration_s"], 10)
    self.assertEqual(executor.active("engineering"), [])

def test_output_capped(self):
    out = executor.run(
        [sys.executable, "-c", "print('x' * 100000)"],
        cwd=self.tmp.name, division="engineering")
    self.assertLessEqual(len(out["stdout"]) + len(out["stderr"]), 8100)
```

Plus: exit code diteruskan, cwd di luar yang diizinkan adalah urusan pemanggil (runner menerima cwd apa adanya), kill_division membunuh proses tidur yang sedang jalan di thread lain.

- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement** `core/executor.py`.
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: sandbox runner eksekusi dengan env bersih dan batas keras`

### Task 2: Tool run_command + allowlist argv

**Files:**
- Modify: `core/tools.py` (`run_command`), `core/context.py` (instruksi tool)
- Test: perluas `tests/test_tools.py`

**Interfaces:**
- Consumes: `executor.run` dari Task 1; root/deny Fase 1.
- Produces: `run_command {argv: [...], cwd?: "work/<divisi>/..."}`. Validasi sebelum eksekusi: `exec.enabled` harus true; argv[0] basename ada di `exec.allowlist`; aturan per perintah:
  - `python3`/`node`: argumen pertama wajib path script di dalam `work/<divisi>/` atau `work/shared/` (atau `python3 -m unittest` dengan cwd folder divisi); flag `-c`/`-e` ditolak.
  - `git`: subcommand hanya `status`, `diff`, `log`, `show`; cwd folder kerja/proyek.
  - `ls`/`cat`/`head`/`tail`/`wc`/`grep`/`find`: setiap argumen yang terlihat seperti path wajib resolve di dalam read roots dan lolos daftar tolak; flag yang menulis (`-o`, `--output`, `-i`, `-delete`, `-exec`) ditolak.
  - cwd default `work/<divisi>/`, wajib di dalam folder divisi/shared/proyek terdaftar.
- Hasil tool: ringkasan `exit <code> (<durasi>d)` + stdout/stderr terpotong. Perintah di luar allowlist: outcome penolakan yang menyebut perintahnya dan menyuruh `request_approval` dengan kind sesuai dampak, lalu menjalankan ulang dengan `approval_id` setelah disetujui (jalur itu Task 3; di task ini outcome-nya sudah menyebutnya).

- [ ] **Step 1: Write the failing tests** — script Python di folder divisi jalan dan outputnya kembali; `python3 -c` ditolak; script di folder divisi lain ditolak; `cat ../../config.local.json` ditolak; `git push` ditolak; `rm` di luar allowlist ditolak dengan instruksi approval; argumen metakarakter shell (`; rm -rf`) diperlakukan teks dan tidak mengeksekusi apa pun.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: tool run_command dengan allowlist dan validasi argv`

### Task 3: Approval perintah sekali pakai

**Files:**
- Modify: `core/db.py` (kolom `consumed_at`), `core/approvals.py` (`consume`), `core/tools.py` (jalur `approval_id`)
- Test: perluas `tests/test_approvals.py` + `tests/test_tools.py`

**Interfaces:**
- Produces: sidik perintah `approvals.command_fingerprint(argv, cwd) -> str` (SHA-256 JSON argv+cwd). Agent menyertakan sidik itu di detail approval? Tidak: server menghitung sidik dari argv yang diajukan saat `run_command` dirujuk, dan mencocokkannya dengan sidik yang tercatat saat approval dibuat. Agar sidik tercatat, aksi `request_approval` menerima field opsional `command: {argv, cwd}`; server menyimpan sidiknya di kolom baru `command_fingerprint`. `approvals.consume(conn, approval_id, agent, fingerprint) -> dict` atomik `BEGIN IMMEDIATE`: hanya status `approved`, `consumed_at` kosong, agent sama, sidik sama; sekali konsumsi menandai `consumed_at`. `run_command` dengan `approval_id`: lewati allowlist, tetap wajib cwd sah + daftar tolak argumen + sandbox Task 1; konsumsi terjadi sebelum eksekusi dimulai.

- [ ] **Step 1: Write the failing tests** — alur penuh: `rm` ditolak, agent request approval kind hapus dengan command, Bos approve, run_command dengan approval_id jalan sekali, pemakaian kedua ditolak; approval divisi lain ditolak; argv diubah sedikit ditolak; approval pending/rejected/kedaluwarsa ditolak; dua konsumsi bersamaan hanya satu menang.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: perintah luar allowlist jalan sekali lewat approval Bos`

### Task 4: Kill switch menghentikan eksekusi

**Files:**
- Modify: `core/heartbeat.py` (kill/revive), `server.py` (status proses berjalan)
- Test: perluas `tests/test_executor.py` + `tests/test_heartbeat.py`

**Interfaces:**
- Consumes: `executor.kill_division/kill_all/active` dari Task 1.
- Produces: `Scheduler.kill(division)` dan kill global memanggil pembunuhan proses divisi terkait; `status_view` memuat `exec_active` (divisi, argv ringkas, umur detik). Agent yang perintahnya dibunuh menerima outcome eksekusi gagal/dibunuh dan loop berhenti karena status killed dicek tiap langkah (perilaku Fase 0).

- [ ] **Step 1: Write the failing tests** — perintah tidur 30 detik jalan di thread, kill divisi, proses mati < 5 detik dan registry kosong; kill global membunuh dua divisi; status memuat proses berjalan.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: kill switch membunuh eksekusi yang sedang berjalan`

### Task 5: Folder proyek terdaftar Bos

**Files:**
- Modify: `core/tools.py` (root baca/tulis/cwd dari `project_roots`), `core/db.py` (default `project_roots: []`), `docs/deploy.md`
- Test: perluas `tests/test_tools.py`

**Interfaces:**
- Produces: path absolut di `cfg["project_roots"]` ikut jadi read root dan write root; tulis ke folder proyek memakai lock per folder yang sama dengan shared (satu agent satu waktu); daftar tolak tetap berlaku di dalamnya; `run_command` cwd boleh di folder proyek; script Python/Node boleh dari folder proyek. Tanpa entri config, tidak ada folder proyek yang terbuka.

- [ ] **Step 1: Write the failing tests** — folder proyek uji bisa dibaca/ditulis/dijadikan cwd; folder di luar daftar tetap ditolak; dua divisi menulis folder proyek sama, yang kedua kena lock; file `*.env` di folder proyek tetap ditolak.
- [ ] **Step 2: Run, verify fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run full suite, hijau**
- [ ] **Step 5: Commit** `feat: folder proyek terdaftar Bos untuk baca tulis dan eksekusi`

### Task 6: UI eksekusi

**Files:**
- Modify: `static/index.html`, `static/app.js`, `static/style.css`
- Test: verifikasi visual screenshot CDP (pola Fase 1)

**Interfaces:**
- Consumes: `exec_active` + allowlist dari status (Task 4), audit `tool_call` yang sudah ada.
- Produces: panel "Eksekusi" menampilkan allowlist perintah, proses yang sedang berjalan (divisi, perintah, umur), dan riwayat `run_command` terakhir dari audit. Approval perintah menampilkan argv persisnya di kartu approval agar Bos memutuskan dengan mata terbuka. Semua output ter-escape, anti-slop mode during.

- [ ] **Step 1: Implement UI**
- [ ] **Step 2: Verifikasi visual** screenshot dashboard data uji berisi proses berjalan + approval perintah.
- [ ] **Step 3: Run full suite, hijau**
- [ ] **Step 4: Commit** `feat: UI panel eksekusi dan argv approval perintah`

### Task 7: E2E + deploy + uji hidup + final review

**Files:**
- Modify: `tests/test_e2e.py`, `README.md`, `docs/deploy.md`
- Test: e2e mock + verifikasi publik

**Interfaces:**
- Produces: e2e satu alur: Bos task ke engineering, Rendra tulis script di foldernya, jalankan via run_command, hasil masuk laporan, coba perintah luar allowlist, approval Bos, jalan sekali, pemakaian kedua ditolak. Deploy STB, uji hidup task nyata kecil ke Rendra (script hitung sesuatu di foldernya), final review whole-branch mata kedua + fix pass seperti Fase 0/1 sebelum dinyatakan selesai.

- [ ] **Step 1: Write e2e test, run, perbaiki yang kurang**
- [ ] **Step 2: Full suite hijau, commit** `test: end-to-end Fase 2 eksekusi dan approval perintah`
- [ ] **Step 3: Deploy STB** tar pipe pengecualian wajib; health lokal + publik 200; hostname lama tetap hidup.
- [ ] **Step 4: Uji hidup** task nyata ke engineering; laporkan bukti (task id, perintah yang jalan, output, budget).
- [ ] **Step 5: Final review + fix pass + redeploy**, commit docs, push.

---

## Catatan keputusan plan (koreksi kalau tidak sreg)

- Eksekusi di STB, bukan VM: server produksi sudah di STB sejak Fase 0, jadi sandbox-nya di sana dengan batas keras. Eksekusi di laptop lo via SSH tetap fase lanjut dan butuh persetujuan terpisah, sesuai spec.
- Batas jujur sandbox: script Python/Node yang diizinkan pada dasarnya bisa membaca file apa pun yang bisa dibaca user server di STB, termasuk di luar folder kerja. Allowlist + env bersih + cwd membatasi kecelakaan dan kebocoran kunci, bukan penyerang yang sudah mengendalikan agent sepenuhnya. Isolasi namespace (netns/mount ns seperti eksperimen Noirskala) adalah penguat fase lanjut bila lo mau; plan ini tidak mengklaimnya.
- Network dari proses anak tidak diblokir di Fase 2 (perintah allowlist tidak membutuhkannya, tapi script bisa membuka socket). Egress STB adalah IP rumah; ini dicatat sebagai risiko terbuka untuk keputusan lo, dengan opsi blokir network sebagai task tambahan sebelum eksekusi menyala.
- Perintah luar allowlist tidak membuat kind approval baru: empat kind tetap terkunci, agent memilih kind sesuai dampak, dan sidik argv mengikat persetujuan ke perintah persisnya.
- Allowlist awal sempit dan bisa lo ubah di config produksi tanpa deploy kode.
