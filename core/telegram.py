"""Gateway Telegram: grup perusahaan sebagai kanal Bos <-> agent.

Owner hanya memberi perintah eksplisit di grup yang terdaftar:
- /brief <teks>        -> brief_company (diskusi adaptif, lihat
                          core/discussions.start_brief)
- /task <divisi> <teks> -> task langsung ke satu kepala divisi
                          (setara brief_agent internal)
- /status, /help      -> ringkasan / bantuan

Pesan biasa diabaikan: grup bukan tempat membakar budget LLM tanpa
perintah. Keputusan approval dan kill switch TIDAK bisa dari Telegram
di v1; pagar Bos tetap hanya di UI/token Bos.

Transport HTTP (urllib) bisa di-inject untuk test. Offset update dan
kaitan chat->diskusi disimpan di kv SQLite supaya restart tidak
memutar ulang update atau memposting ulang pesan yang sama.
"""
import json
import os
import threading
import urllib.error
import urllib.request

from core import audit, bus, discussions, llm, profiles, tasks

API_BASE = "https://api.telegram.org"
MAX_MESSAGE = 4000  # batas aman di bawah limit 4096 Telegram
KV_OFFSET = "telegram_offset"
KV_LINKS = "telegram_links"


class TelegramError(Exception):
    pass


class TelegramClient:
    """Klien Bot API minimal: getUpdates (long poll) + sendMessage."""

    def __init__(self, token, timeout=30):
        self.token = token
        self.timeout = timeout

    def _call(self, method, payload, timeout=None):
        req = urllib.request.Request(
            f"{API_BASE}/bot{self.token}/{method}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(
                    req, timeout=timeout or self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise TelegramError(f"{method}: {e}") from e
        if not data.get("ok"):
            raise TelegramError(
                f"{method}: {data.get('description', 'gagal')}")
        return data.get("result") or []

    def get_updates(self, offset, timeout):
        return self._call("getUpdates",
                          {"offset": offset, "timeout": int(timeout),
                           "allowed_updates": ["message"]},
                          timeout=timeout + 10)

    def send_message(self, chat_id, text):
        return self._call("sendMessage",
                          {"chat_id": chat_id, "text": text})


def split_text(text, limit=MAX_MESSAGE):
    """Pecah teks menjadi potongan <= limit di batas baris bila bisa."""
    text = str(text or "")
    if len(text) <= limit:
        return [text] if text else []
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit and current:
            chunks.append(current)
            current = ""
        current += line
    if current:
        chunks.append(current)
    return chunks


def _targets(agents_dir):
    """Peta token target -> division: id divisi dan nama kepala."""
    mapping = {}
    labels = {}
    for div in profiles.list_divisions(agents_dir):
        try:
            profile = profiles.load_profile(agents_dir, div)
        except Exception:
            continue
        labels[div] = profile.name or div
        mapping[div.lower()] = div
        mapping[div.replace("-", "").lower()] = div
        if profile.name:
            mapping[profile.name.strip().lower()] = div
    return mapping, labels


def parse_command(text, targets):
    """Uraikan pesan grup menjadi perintah, atau None bila bukan.

    Mengembalikan dict kind=brief|task|status|help|unknown_target.
    targets: peta token (id divisi/nama kepala) -> division.
    """
    raw = str(text or "").strip()
    if not raw.startswith("/"):
        return None
    head, _, rest = raw.partition(" ")
    cmd = head[1:].split("@", 1)[0].lower()  # buang suffix @BotName
    rest = rest.strip()
    if cmd in ("brief", "perusahaan"):
        return {"kind": "brief", "text": rest}
    if cmd == "task":
        if not rest:
            return {"kind": "task", "target": "", "text": ""}
        token, _, body = rest.partition(" ")
        key = token.lstrip("@#").lower()
        division = targets.get(key) or targets.get(key.replace("-", ""))
        return {"kind": "task", "target": token,
                "division": division, "text": body.strip()}
    if cmd == "status":
        return {"kind": "status"}
    if cmd in ("help", "start"):
        return {"kind": "help"}
    return {"kind": "unknown_command", "command": cmd}


HELP_TEXT = (
    "Noir Company di Telegram. Perintah yang tersedia:\n"
    "/brief <teks> — kirim brief ke perusahaan (diskusi otomatis, "
    "kesimpulan jadi task, moderator me-review hasilnya)\n"
    "/task <divisi atau nama kepala> <teks> — task langsung ke satu "
    "divisi (contoh: /task research riset tren AI)\n"
    "/status — ringkasan: diskusi terbuka, approval menunggu, "
    "kill switch\n"
    "/help — bantuan ini\n\n"
    "Di grup khusus perusahaan, pesan biasa langsung membuka diskusi "
    "antar-Muse. Di grup lain pesan biasa diabaikan. Approval dan "
    "kill switch hanya lewat dashboard token Bos.")


class TelegramGateway:
    def __init__(self, app, client, cfg):
        self.app = app
        self.conn = app.conn
        self.cfg = cfg or {}
        self.client = client
        self.allowed_chat_ids = {
            int(x) for x in (self.cfg.get("allowed_chat_ids") or [])}
        self.owner_user_ids = {
            int(x) for x in (self.cfg.get("owner_user_ids") or [])}
        self.plain_chat_ids = {
            int(x) for x in
            (self.cfg.get("plain_discussion_chat_ids") or [])}
        self.poll_timeout = int(self.cfg.get("poll_timeout_s", 25))
        self._stopped = threading.Event()
        self._thread = None
        self._targets, self._labels = _targets(app.cfg["agents_dir"])
        self.offset = self._load_offset()
        self.links = self._load_links()

    # ---------- state persisten ----------

    def _load_offset(self):
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key=?", (KV_OFFSET,)).fetchone()
        try:
            return int(row["value"]) if row else 0
        except (TypeError, ValueError):
            return 0

    def _load_links(self):
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key=?", (KV_LINKS,)).fetchone()
        if not row or not row["value"]:
            return {}
        try:
            data = json.loads(row["value"])
            return data if isinstance(data, dict) else {}
        except (TypeError, ValueError):
            return {}

    def _save_state(self):
        self.conn.execute(
            "INSERT INTO kv(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=?",
            (KV_OFFSET, str(self.offset), str(self.offset)))
        self.conn.execute(
            "INSERT INTO kv(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=?",
            (KV_LINKS, json.dumps(self.links),
             json.dumps(self.links)))
        self.conn.commit()

    # ---------- loop ----------

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stopped.clear()
        self._thread = threading.Thread(
            target=self._run, name="telegram-gateway", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopped.set()

    def _run(self):
        while not self._stopped.is_set():
            try:
                self.poll_once()
            except TelegramError as e:
                audit.log(self.conn, "system", "telegram_error",
                          {"error": str(e)[:300]})
                self._stopped.wait(5)
            except Exception as e:  # gateway tidak boleh mati diam-diam
                audit.log(self.conn, "system", "telegram_error",
                          {"error": str(e)[:300]})
                self._stopped.wait(5)

    def poll_once(self):
        """Satu siklus: ambil update, proses, posting balasan. Testable."""
        updates = self.client.get_updates(self.offset, self.poll_timeout)
        for update in updates or []:
            self._process_update(update)
            uid = update.get("update_id")
            if isinstance(uid, int) and uid >= self.offset:
                self.offset = uid + 1
        self._save_state()
        self.flush_outbound()
        return len(updates or [])

    # ---------- inbound ----------

    def _allowed(self, chat_id, user_id):
        if chat_id not in self.allowed_chat_ids:
            return False
        if self.owner_user_ids and user_id not in self.owner_user_ids:
            return False
        return True

    def _reply(self, chat_id, text):
        for chunk in split_text(text):
            self.client.send_message(chat_id, chunk)

    def _process_update(self, update):
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        chat_id, user_id = chat.get("id"), sender.get("id")
        text = msg.get("text") or ""
        if sender.get("is_bot") or not text:
            return
        if not isinstance(chat_id, int) or not self._allowed(
                chat_id, user_id):
            audit.log(self.conn, "system", "telegram_ignored",
                      {"chat_id": chat_id})
            return
        cmd = parse_command(text, self._targets)
        if cmd is None:
            if chat_id in self.plain_chat_ids:
                self._handle_external_brief(chat_id, text)
            return  # pesan biasa di chat lain: diam
        kind = cmd["kind"]
        if kind == "help":
            self._reply(chat_id, HELP_TEXT)
        elif kind == "unknown_command":
            self._reply(chat_id,
                        f"Perintah /{cmd['command']} tidak dikenal. "
                        f"Ketik /help.")
        elif kind == "status":
            self._reply(chat_id, self._status_text())
        elif kind == "brief":
            self._handle_brief(chat_id, cmd)
        elif kind == "task":
            self._handle_task(chat_id, cmd)

    def _handle_brief(self, chat_id, cmd):
        if not cmd["text"]:
            self._reply(chat_id, "Brief kosong. Format: /brief <teks>")
            return
        try:
            discussion_id, plan = discussions.start_brief(
                self.conn, cmd["text"], self.app.cfg["agents_dir"],
                created_by="bos", cfg=self.app.cfg.get("discussion"))
        except discussions.DiscussionRejected as e:
            self._reply(chat_id, f"Brief ditolak: {e}")
            return
        disc = discussions.get(self.conn, discussion_id)
        self.links.setdefault(str(chat_id), []).append({
            "discussion_id": discussion_id,
            "thread_id": disc["thread_id"],
            "cursor": 0,
            "tasks_announced": [],
        })
        self._save_state()
        speaker = self.app.scheduler.prompt_discussion_turn(
            discussion_id)
        names = ", ".join(
            f"{self._labels.get(d, d)} ({d})"
            for d in plan["participants"])
        self._reply(
            chat_id,
            f"Brief diterima. Diskusi #{discussion_id} dibuka — "
            f"peserta: {names}. Moderator: "
            f"{self._labels.get(plan['moderator'], plan['moderator'])}. "
            f"Pembicara pertama: {speaker}.")

    def _handle_external_brief(self, chat_id, text):
        brief = str(text or "").strip()
        if not brief:
            return
        cfg = {**(self.app.cfg.get("discussion") or {}),
               "auth": self.app.cfg.get("auth", {})}
        try:
            discussion_id, plan = discussions.start_external_brief(
                self.conn, brief, self.app.cfg["agents_dir"],
                created_by="bos", cfg=cfg)
        except discussions.DiscussionRejected as e:
            self._reply(chat_id, f"Brief ditolak: {e}")
            return
        disc = discussions.get(self.conn, discussion_id)
        self.links.setdefault(str(chat_id), []).append({
            "discussion_id": discussion_id,
            "thread_id": disc["thread_id"],
            "cursor": 0,
            "tasks_announced": [],
            "final_cursor": 0,
        })
        self._save_state()
        names = ", ".join(
            f"{self._labels.get(d, d)} ({d})"
            for d in plan["participants"])
        self._reply(
            chat_id,
            f"Diskusi eksternal #{discussion_id} dibuka — peserta: "
            f"{names}. Moderator: "
            f"{self._labels.get(plan['moderator'], plan['moderator'])}. "
            f"Tiap Muse mengambil gilirannya via MCP.")

    def _handle_task(self, chat_id, cmd):
        division = cmd.get("division")
        if not division:
            heads = ", ".join(
                f"{d} ({self._labels.get(d, d)})"
                for d in sorted(set(self._targets.values())))
            self._reply(
                chat_id,
                f"Divisi '{cmd.get('target', '')}' tidak dikenal. "
                f"Pilihan: {heads}")
            return
        if not cmd["text"]:
            self._reply(
                chat_id,
                f"Isi task kosong. Format: /task {division} <teks>")
            return
        title = " ".join(cmd["text"].split())[:120]
        try:
            task_id = tasks.create(
                self.conn, title, cmd["text"], division, "bos",
                cfg=self.app.cfg.get("tasks"))
        except tasks.TaskRejected as e:
            self._reply(chat_id, f"Task ditolak: {e}")
            return
        audit.log(self.conn, "bos", "create_task",
                  {"task": task_id, "owner": division, "via": "telegram"})
        self.app.scheduler.wake(division, "brief Telegram Bos",
                                priority=llm.PRIO_BOS)
        self._reply(
            chat_id,
            f"Task #{task_id} untuk "
            f"{self._labels.get(division, division)} ({division}) "
            f"dibuat dan divisi itu dibangunkan.")

    def _status_text(self):
        open_disc = self.conn.execute(
            "SELECT COUNT(*) AS c FROM discussions WHERE status IN "
            "('jalan','kesimpulan')").fetchone()["c"]
        pending = self.conn.execute(
            "SELECT COUNT(*) AS c FROM approvals WHERE status='pending'"
        ).fetchone()["c"]
        ks = self.conn.execute(
            "SELECT value FROM kv WHERE key='kill_switch'").fetchone()
        kill = "AKTIF" if ks and ks["value"] == "on" else "mati"
        return (f"Diskusi terbuka: {open_disc}\n"
                f"Approval menunggu Bos (di dashboard): {pending}\n"
                f"Kill switch: {kill}")

    # ---------- outbound ----------

    def flush_outbound(self):
        """Posting pesan diskusi/task baru ke grup terkait."""
        changed = False
        for chat_id, discs in list(self.links.items()):
            for link in discs:
                disc = discussions.get(
                    self.conn, link["discussion_id"])
                if disc is None:
                    continue
                rows = bus.thread_messages(
                    self.conn, disc["thread_id"])
                for row in rows:
                    if row["id"] <= link["cursor"]:
                        continue
                    link["cursor"] = row["id"]
                    changed = True
                    if row["kind"] == "discuss":
                        label = (f"{self._labels.get(row['sender'], row['sender'])}"
                                 f" · {row['sender']}")
                        self._reply(chat_id, f"[{label}]\n{row['body']}")
                    elif row["kind"] == "conclusion":
                        label = (f"{self._labels.get(row['sender'], row['sender'])}"
                                 f" · {row['sender']}")
                        self._reply(
                            chat_id,
                            f"[{label} — kesimpulan diskusi "
                            f"#{disc['id']}]\n{row['body']}")
                for task_id in {disc.get("task_id"),
                                disc.get("review_task_id")}:
                    if not task_id or task_id in link["tasks_announced"]:
                        continue
                    task = tasks.get(self.conn, task_id)
                    if task and task["status"] in ("selesai", "gagal"):
                        link["tasks_announced"].append(task_id)
                        changed = True
                        result = str(task.get("result") or "")[:1500]
                        self._reply(
                            chat_id,
                            f"Task #{task_id} {task['status']}: "
                            f"{task['title']}"
                            + (f"\n{result}" if result else ""))
                if disc.get("external_mode"):
                    row = self.conn.execute(
                        "SELECT * FROM messages WHERE kind='report' "
                        "AND sender=? AND body LIKE ? AND id>? "
                        "ORDER BY id LIMIT 1",
                        (disc["moderator"],
                         f"[diskusi#{disc['id']} final]%",
                         int(link.get("final_cursor", 0)))).fetchone()
                    if row:
                        link["final_cursor"] = row["id"]
                        changed = True
                        self._reply(chat_id, row["body"])
        if changed:
            self._save_state()


def build_gateway(app):
    """Bangun gateway bila config mengaktifkan dan token tersedia."""
    cfg = app.cfg.get("telegram") or {}
    if not cfg.get("enabled"):
        return None
    env_name = cfg.get("bot_token_env") or "NC_TELEGRAM_BOT_TOKEN"
    token = os.environ.get(env_name, "")
    if not token:
        return None
    client = TelegramClient(token)
    return TelegramGateway(app, client, cfg)
