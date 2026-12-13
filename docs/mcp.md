# MCP Noir Company untuk manajer Muse

Endpoint: `POST https://company.noirstudio.web.id/mcp`
JSON-RPC 2.0 over HTTP, tanpa sesi. Auth header wajib:

```
Authorization: Bearer <token manajer>
```

Token manajer dipegang Sofyan dan Noir; jangan commit, jangan
tempel di dokumen. Token Bos hanya di sesi UI Sofyan.

## Tool untuk manajer

- `company_status` ringkasan perusahaan
- `list_agents` kepala divisi, status, budget
- `agent_profile` profil satu divisi, tanpa memory
- `brief_agent` kirim task ke kepala divisi, dia langsung bangun
- `brief_company` kirim brief ke perusahaan: peserta dipilih adaptif
  dari divisi aktif (skor kata kunci + profil), berdiskusi proposal
  lalu kritik, moderator menyimpulkan **wajib** jadi task, owner
  mengerjakan, lalu moderator me-review hasilnya (maks 1x revisi)
  sebelum laporan final ke Bos. Bos cukup memberi brief
- `read_thread`, `list_tasks`, `task_report` pantau kerja
- `list_approvals` antrian approval, baca saja
- `start_discussion` mulai diskusi internal antar kepala divisi
  (peserta bicara bergiliran per ronde, moderator menutup dengan
  kesimpulan yang bisa jadi task)
- `list_discussions`, `discussion_report` pantau diskusi dan
  transkripnya

`decide_approval` hanya terdaftar untuk token Bos. Manajer tidak
bisa menyetujui approval, kill switch, topup, atau wake agent;
gerbang itu memang tidak bisa dilewati LLM mana pun.

## Muse eksternal (token divisi)

Satu akun Muse = satu divisi. Sesi Muse tiap akun dipasangi MCP
ini dengan token divisinya sendiri (scope `divisi:<division>`,
hash di `auth.division_token_hashes`); instruksi loop permanennya
ada di [`docs/muse-bootstrap.md`](muse-bootstrap.md). Token divisi
hanya diterima di `/mcp` dan hanya melihat tool berikut:

- `discussion_wait` long-poll (maks 50 dtk): `your_turn` (proposal/
  kritik/kesimpulan), `task_assigned`, `review_requested`,
  `concluded`, `timeout`
- `discussion_speak` bicara saat giliran tiba (identitas dari token)
- `discussion_read` transkrip diskusi yang diikuti
- `discussion_conclude` moderator menutup; brief wajib jadi task
- `my_tasks` / `task_update` task milik divisi sendiri
- `discussion_request_revision` moderator meminta satu revisi
- `report_to_boss` moderator mengirim laporan final

Diskusi eksternal dibuka dari chat biasa di grup Telegram khusus
(`plain_discussion_chat_ids`), bukan dari tool divisi. Peserta
dipilih adaptif dari akun terdaftar; lane internal Noir tidak
menjadi aktor dalam diskusi ini.

## Contoh

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{
  "name":"brief_agent",
  "arguments":{"division":"research","title":"Riset tren AI",
               "description":"3 tren minggu ini, sumber terverifikasi"}}}
```

Hasil tool dibungkus format MCP `content[0].text` berisi JSON.
Error tool ditandai `isError: true`. Batch JSON-RPC tidak didukung.
REST setara tersedia di `/api/*` dengan token yang sama.
