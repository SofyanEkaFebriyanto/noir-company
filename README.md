# Noir Company

Perusahaan AI pribadi Sofyan Eka Febriyanto: 18 kepala divisi sebagai
agent nyata yang otonom, saling ngobrol, dan kerja nyata membantu semua
task digital Sofyan. Bukan SaaS, bukan dijual.

- Desain: `docs/superpowers/specs/2026-12-09-noir-company-design.md`
- Plan Fase 0: `docs/superpowers/plans/2026-12-09-noir-company-fase-0-fondasi.md`

Status: Fase 3 hidup di https://company.noirstudio.web.id sejak
2026-12-09 (server di STB, lihat `docs/deploy.md`): lane LLM per
divisi, task board + delegasi, tool baca/tulis berpagar, approval
queue 4 kind, digest pagi 07:05 WIB, eksekusi teknis allowlist
di sandbox (env bersih, batas keras, kill switch membunuh proses),
perintah luar allowlist sekali jalan lewat approval Bos, folder
proyek terdaftar Bos, endpoint MCP manajer Muse (decide approval
hanya Bos), goals perusahaan, relay digest dan pengingat approval
ke chat Sofyan, mode diskusi internal antar kepala divisi (peserta
2 sampai 6, bicara bergiliran 1 sampai 3 ronde, moderator menutup
dengan kesimpulan yang bisa langsung jadi task; mulai dari UI,
REST `/api/discussions`, MCP `start_discussion`, atau aksi agent
`start_discussion`).

Jalan lokal: `python3 server.py` (config di `config.json`, rahasia
produksi di `config.local.json` yang tidak di-commit). Test:
`python3 -m unittest discover -s tests -v`.
