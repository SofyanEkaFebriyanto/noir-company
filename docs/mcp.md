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
