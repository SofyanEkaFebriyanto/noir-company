# Deploy Noir Company

Produksi jalan di STB H680P (24/7), bukan VM: tunnel Cloudflare yang
memegang hostname publik berujung di STB, dan VM bisa di-replace
kapan saja.

## Komponen

- Kode: `~/noir-company` di STB (salinan repo ini tanpa `.git`).
- Service: `systemctl --user noir-company.service`
  (unit di `~/.config/systemd/user/noir-company.service`,
  `Restart=on-failure`, enable saat boot user).
- Config produksi: `config.local.json` di folder kode (gitignored):
  lane global `http://localhost:20128/v1` (9Router STB), model
  `agnes/agnes-3.0-flash`, `api_key_env: NC_LANE_KEY`, hash token
  Bos/manajer.
- Lane per divisi (Fase 1): tambah kunci `lanes` di
  `config.local.json`, satu entri per divisi
  `{"url": "...", "model": "...", "api_key_env": "NC_LANE_<DIVISI>"}`.
  Kunci API tiap lane masuk `~/.config/noir-company/env` di STB
  sebagai env var itu, lalu restart service. Divisi tanpa entri
  memakai lane global. Antrian terpisah per lane, jadi provider
  berbeda jalan paralel.
- Folder kerja agent: `work/<divisi>/` dan `work/shared/` di folder
  kode STB. Isi folder ini data hidup, jangan ditimpa tar deploy
  (kecualikan `noir-company/work`).
- Kunci lane: `~/.config/noir-company/env` di STB (chmod 600),
  dibaca systemd sebagai EnvironmentFile. Nilai kunci tidak pernah
  masuk repo, chat, atau log.
- Token asli Bos/manajer: dipegang Sofyan; salinan di VM Noir
  `~/.config/noir-company/tokens.txt` (chmod 600).
- Data: `data/noir-company.db` (SQLite) di folder kode STB.
  Memory agent: `agents/<divisi>/MEMORY.md` di STB adalah yang hidup;
  versi repo adalah seed awal.

## Akses publik

- `https://company.noirstudio.web.id` lewat tunnel `9router-stb`
  (ingress `~/.cloudflared/config-9router.yml` di STB:
  company.noirstudio.web.id -> http://localhost:8096).
- DNS: CNAME proxied `company` di zone noirstudio.web.id ke
  `47c008da-c1f3-487a-bdd4-33ff646b168d.cfargotunnel.com`.
- Semua endpoint API wajib token kecuali `GET /api/health`. Shell UI
  statis (`/`, `/static/*`) publik tanpa data; token dicek di API.
- Backup config tunnel sebelum perubahan ingress:
  `config-9router.yml.bak-20261209-company`.

## Update kode

1. Commit dan push dari VM.
2. Salin ke STB:
   `tar czf - --exclude=noir-company/.git --exclude=noir-company/.superpowers --exclude='*/__pycache__' --exclude=noir-company/data --exclude=noir-company/config.local.json --exclude='noir-company/agents/*/MEMORY.md' noir-company | ssh-stb.sh stb "tar xzf - -C ~"`
   Pengecualian wajib: `config.local.json` (lane + hash token produksi)
   dan `agents/*/MEMORY.md` (memory agent yang hidup) tidak boleh
   tertimpa versi VM/repo.
3. `systemctl --user restart noir-company.service` di STB, cek
   `curl http://127.0.0.1:8096/api/health`.

## Verifikasi deploy 2026-12-09

- health publik 200, status tanpa token 401, manajer 200,
  kill-switch dengan token manajer 403.
- Hostname lama tetap hidup setelah ingress ditambah:
  sefy.my.id 200, kantorv3 200, noir.sefy.my.id 200.
- Brief pertama ke Nadia (marketing) dijawab laporan ke Bos dalam
  hitungan detik lewat lane 9Router asli; audit lengkap.

## Eksekusi teknis (Fase 2)

Config produksi `config.local.json` bisa menimpa:

```json
{
  "exec": {"enabled": true, "timeout_s": 60,
           "allowlist": ["python3", "node", "git", "ls", "cat",
                         "head", "tail", "wc", "grep", "find"]},
  "project_roots": []
}
```

`project_roots` adalah daftar path absolut folder proyek yang Bos
daftarkan untuk dibaca, ditulis, dan dijadikan cwd eksekusi agent.
Kosong berarti tidak ada folder proyek yang terbuka. Perintah di
luar allowlist hanya jalan sekali lewat approval Bos yang terikat
sidik argv persisnya.
