"""Scheduler heartbeat: bangunkan agent, loop terbatas, anti-loop, rem."""
import itertools
import os
import queue
import threading
from datetime import datetime, timedelta, timezone

from core import actions as actions_mod
from core import (approvals, audit, budget, bus, context, digest,
                  discussions, executor, goals, llm, profiles, tasks,
                  tools)

WIB = timezone(timedelta(hours=7), "WIB")
MAX_MEMORY_FILE = 64 * 1024


def is_quiet(now_wib, cfg):
    """Jam tenang: 23:00-06:00 WIB, atau weekend di luar 08:00-20:00."""
    local = now_wib.astimezone(WIB)
    if local.hour >= 23 or local.hour < 6:
        return True
    if local.weekday() >= 5 and not (8 <= local.hour < 20):
        return True
    return False


class Scheduler:
    def __init__(self, conn, cfg, queue_, agents_dir, policy_text):
        self.conn = conn
        self.cfg = cfg
        self.queue = queue_
        self.agents_dir = agents_dir
        self.policy_text = policy_text
        self._wakes = queue.PriorityQueue()
        self._counter = itertools.count()
        self._running = set()
        self._queued = set()
        # divisi moderator -> discussion_id yang sedang direview;
        # create_task berikutnya dari moderator itu = task revisi.
        self._pending_review = {}
        self._lock = threading.Lock()
        self._threads = []
        self._stopped = threading.Event()

    # ---------- status & kill switch ----------

    def _ensure_agent_row(self, division):
        profile = profiles.load_profile(self.agents_dir, division)
        self.conn.execute(
            "INSERT OR IGNORE INTO agents(id, division, name, created_at) "
            "VALUES(?,?,?,?)",
            (division, division, profile.name,
             datetime.now(timezone.utc).isoformat()))
        self.conn.commit()
        return profile

    def _set_status(self, division, status):
        self.conn.execute(
            "UPDATE agents SET status=? WHERE id=?", (status, division))
        self.conn.commit()

    def agent_status(self, division):
        row = self.conn.execute(
            "SELECT status FROM agents WHERE id=?", (division,)).fetchone()
        return row["status"] if row else "sleeping"

    def kill_switch_on(self):
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key='kill_switch'").fetchone()
        return bool(row and row["value"] == "on")

    def kill(self, division=None):
        """division None = kill switch global."""
        if division is None:
            self.conn.execute(
                "INSERT INTO kv(key,value) VALUES('kill_switch','on') "
                "ON CONFLICT(key) DO UPDATE SET value='on'")
            self.conn.commit()
            audit.log(self.conn, "bos", "kill_switch", {"scope": "global"})
            executor.kill_all()
        else:
            self._ensure_agent_row(division)
            self._set_status(division, "killed")
            audit.log(self.conn, "bos", "kill_agent", {"agent": division})
            executor.kill_division(division)

    def revive(self, division=None):
        if division is None:
            self.conn.execute(
                "INSERT INTO kv(key,value) VALUES('kill_switch','off') "
                "ON CONFLICT(key) DO UPDATE SET value='off'")
            self.conn.commit()
            audit.log(self.conn, "bos", "kill_switch_off",
                      {"scope": "global"})
        else:
            self._ensure_agent_row(division)
            self._set_status(division, "sleeping")
            audit.log(self.conn, "bos", "revive_agent",
                      {"agent": division})

    # ---------- wake ----------

    def wake(self, division, reason, priority=llm.PRIO_HEARTBEAT):
        """Enqueue bangun, dikoalesi: satu wake antre per divisi.

        Brief yang masuk saat agent sedang jalan tidak hilang: setelah
        loop selesai, sisa inbox belum terbaca memicu wake baru.
        """
        with self._lock:
            if division in self._queued:
                return
            self._queued.add(division)
        self._wakes.put((priority, next(self._counter), division, reason))

    def start(self):
        self._stopped.clear()
        # Pool wake: lane per divisi paralel tidak berarti bila loop
        # agent serial di satu thread. _running menjaga satu loop
        # per divisi; prioritas antrean tetap berlaku saat worker
        # bebas mengambil wake berikutnya.
        workers = [(self._wake_worker, f"wake-worker-{i}")
                   for i in range(8)]
        workers.append((self._routine_ticker, "routine-ticker"))
        for target, name in workers:
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stopped.set()
        for _ in range(8):
            self._wakes.put((99, next(self._counter), None, None))

    def _wake_worker(self):
        while not self._stopped.is_set():
            try:
                _, _, division, reason = self._wakes.get(timeout=5)
            except queue.Empty:
                continue
            if division is None:
                break
            with self._lock:
                self._queued.discard(division)
                if division in self._running:
                    continue
                self._running.add(division)
            try:
                self.run_wake(division, reason)
            except Exception as e:  # worker tidak boleh mati karena 1 agent
                audit.log(self.conn, "system", "wake_error",
                          {"agent": division, "error": str(e)[:300]})
            finally:
                with self._lock:
                    self._running.discard(division)
            if bus.inbox(self.conn, division) and \
                    self.agent_status(division) != "killed" and \
                    not self.kill_switch_on():
                self.wake(division, "inbox tersisa",
                          priority=llm.PRIO_TASK)

    def _routine_ticker(self):
        divisions = profiles.list_divisions(self.agents_dir)
        # geser jadwal awal antar divisi supaya tidak serempak
        now = datetime.now(timezone.utc)
        for i, division in enumerate(divisions):
            key = f"last_routine:{division}"
            row = self.conn.execute(
                "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            if row is None:
                seeded = now - timedelta(minutes=i * 7)
                self.conn.execute(
                    "INSERT OR IGNORE INTO kv(key,value) VALUES(?,?)",
                    (key, seeded.isoformat()))
        self.conn.commit()
        while not self._stopped.is_set():
            self._stopped.wait(60)
            if self._stopped.is_set():
                break
            self._tick_routine()

    def notify_agent(self, division, body):
        """Pesan system ke inbox divisi + bangunkan prioritas approval."""
        key = f"system_thread:{division}"
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        if row:
            thread_id = int(row["value"])
        else:
            thread_id = bus.create_thread(
                self.conn, "system", f"Notifikasi sistem {division}",
                [division])
            self.conn.execute(
                "INSERT INTO kv(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(thread_id)))
            self.conn.commit()
        try:
            bus.send_message(self.conn, thread_id, "system", division,
                             "system", body,
                             max_turns=10 ** 9)
        except bus.ThreadClosed:
            pass
        self.wake(division, "approval", priority=llm.PRIO_APPROVAL)

    def prompt_discussion_turn(self, discussion_id):
        """Kirim prompt giliran ke pembicara diskusi saat ini + bangunkan.

        Prompt yang sama tidak ditumpuk: bila prompt diskusi ini masih
        belum dibaca pembicara, cukup bangunkan dia lagi.
        """
        disc = discussions.get(self.conn, discussion_id)
        if disc is None:
            return None
        speaker = discussions.current_speaker(disc)
        if speaker is None:
            return None
        unread = self.conn.execute(
            "SELECT id FROM messages WHERE thread_id=? AND recipient=? "
            "AND kind='system' AND read_at IS NULL",
            (disc["thread_id"], speaker)).fetchone()
        if unread is None:
            try:
                bus.send_message(
                    self.conn, disc["thread_id"], "system", speaker,
                    "system", discussions.prompt_for(self.conn, disc),
                    max_turns=10 ** 9)
            except bus.ThreadClosed:
                return None
        self.wake(speaker, f"giliran diskusi #{discussion_id}",
                  priority=llm.PRIO_TASK)
        return speaker

    def on_approval_decided(self, approval):
        """Efek keputusan/kedaluwarsa: task terkait + bangunkan peminta."""
        status = approval["status"]
        if approval.get("task_id"):
            task = tasks.get(self.conn, approval["task_id"])
            if task and task["status"] == "menunggu_approval":
                try:
                    if status == "approved":
                        tasks.update(self.conn, task["id"], "bos",
                                     status="jalan")
                    else:
                        tasks.update(
                            self.conn, task["id"], "bos", status="gagal",
                            result=f"approval {status}: "
                                   f"{approval.get('decision_note') or ''}")
                except tasks.TaskRejected:
                    pass
        label = {"approved": "DISETUJUI Bos",
                 "rejected": "DITOLAK Bos",
                 "expired": "KEDALUWARSA tanpa keputusan"}.get(
                     status, status)
        self.notify_agent(
            approval["agent"],
            f"Approval #{approval['id']} [{approval['kind']}] "
            f"{approval['title']}: {label}."
            + (f" Catatan Bos: {approval['decision_note']}"
               if approval.get("decision_note") else ""))

    def _tick_routine(self):
        try:
            digest.maybe_send(self)
        except Exception as e:
            audit.log(self.conn, "system", "digest_error",
                      {"error": str(e)[:300]})
        try:
            for approval in approvals.expire_due(self.conn):
                audit.log(self.conn, "system", "approval_expired",
                          {"approval": approval["id"]})
                self.on_approval_decided(approval)
        except Exception as e:
            audit.log(self.conn, "system", "approval_expiry_error",
                      {"error": str(e)[:300]})
        now = datetime.now(timezone.utc)
        quiet = is_quiet(now, self.cfg)
        for division in profiles.list_divisions(self.agents_dir):
            try:
                self._tick_one(division, now, quiet)
            except Exception as e:
                audit.log(self.conn, "system", "ticker_error",
                          {"agent": division, "error": str(e)[:300]})

    def _tick_one(self, division, now, quiet):
        if True:
            profile = profiles.load_profile(self.agents_dir, division)
            interval_h = (self.cfg["heartbeat"]["quiet_hours"] if quiet
                          else profile.config.get(
                              "heartbeat_hours",
                              self.cfg["heartbeat"]["routine_hours"]))
            row = self.conn.execute(
                "SELECT value FROM kv WHERE key=?",
                (f"last_routine:{division}",)).fetchone()
            last = (datetime.fromisoformat(row["value"])
                    if row else now - timedelta(hours=interval_h + 1))
            if now - last >= timedelta(hours=interval_h):
                self.conn.execute(
                    "INSERT INTO kv(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (f"last_routine:{division}", now.isoformat()))
                self.conn.commit()
                self.wake(division, "heartbeat rutin")

    # ---------- inti loop ----------

    def _budget_cfg(self, profile):
        cfg = dict(self.cfg["budget"])
        if profile.config.get("budget_llm_calls"):
            cfg["llm_calls_per_agent_day"] = \
                profile.config["budget_llm_calls"]
        return cfg

    def run_wake(self, division, reason):
        profile = self._ensure_agent_row(division)
        if self.kill_switch_on() or self.agent_status(division) == "killed":
            audit.log(self.conn, "system", "wake_skipped",
                      {"agent": division, "reason": reason})
            return {"steps": 0, "stopped": "killed", "actions": []}
        self._set_status(division, "awake")
        audit.log(self.conn, division, "wake", {"reason": reason})
        peers = [{"division": d,
                  "name": profiles.load_profile(self.agents_dir, d).name}
                 for d in profiles.list_divisions(self.agents_dir)]
        inbox = bus.inbox(self.conn, division)
        inbox_ids = [m["id"] for m in inbox]
        step_results = []
        done_actions = []
        stopped = "max_steps"
        max_steps = profile.config.get(
            "max_steps_per_wake",
            self.cfg["heartbeat"]["max_steps_per_wake"])
        try:
            max_steps = max(1, min(32, int(max_steps)))
        except (TypeError, ValueError):
            max_steps = self.cfg["heartbeat"]["max_steps_per_wake"]
        format_retried = False
        steps = 0
        while steps < max_steps:
            if self.kill_switch_on() or \
                    self.agent_status(division) == "killed":
                stopped = "killed"
                break
            bcfg = self._budget_cfg(profile)
            reserve_day = budget.budget_day(
                None, bcfg.get("reset_hour_wib", 7))
            if not budget.try_consume_llm(self.conn, division, bcfg):
                stopped = "budget"
                self._set_status(division, "budget_out")
                break
            left = budget.remaining(self.conn, division, bcfg)
            messages = context.build_messages(
                profile, self.policy_text, inbox, left, step_results,
                peers=peers,
                active_tasks=tasks.active_for(self.conn, division),
                pending_approvals=approvals.pending_for(
                    self.conn, division),
                goals_block=goals.context_block(self.conn),
                max_steps=max_steps)
            priority = (llm.PRIO_BOS if reason == "bos"
                        else llm.PRIO_TASK if inbox
                        else llm.PRIO_HEARTBEAT)
            future = self.queue.submit(priority, division, messages,
                                       llm.lane_for(self.cfg, division))
            try:
                # Batas tunggu di atas worst-case antrian satu panggilan
                # (3 attempt x 120 dtk + backoff). Timeout bukan berarti
                # panggilan berhenti; refund hanya bila future benar-benar
                # dibatalkan sebelum worker menjalankannya.
                result = future.result(timeout=600)
            except Exception as e:
                if future.cancel() or future.cancelled():
                    budget.refund_llm(self.conn, division, bcfg,
                                      day=reserve_day)
                elif isinstance(e, llm.LaneError):
                    budget.refund_llm(self.conn, division, bcfg,
                                      day=reserve_day)
                audit.log(self.conn, division, "wake_lane_error",
                          {"error": str(e)[:300]})
                stopped = "lane_error"
                break
            steps += 1
            if inbox_ids:
                bus.mark_read(self.conn, division, inbox_ids)
                inbox_ids = []
                inbox = []
            try:
                action = actions_mod.parse_action(result.content)
            except actions_mod.ActionInvalid as e:
                audit.log(self.conn, division, "action_invalid",
                          {"error": str(e), "raw": result.content[:300]})
                if format_retried:
                    stopped = "invalid_action"
                    break
                format_retried = True
                step_results.append(
                    f"Aksi sebelumnya tidak valid ({e}). "
                    f"Jawab hanya satu blok JSON aksi yang benar.")
                continue
            audit.log(self.conn, division, "agent_action",
                      {"type": action.type, "params": action.params})
            done_actions.append(action.type)
            if action.type == "sleep":
                stopped = "sleep"
                break
            if self.kill_switch_on() or \
                    self.agent_status(division) == "killed":
                stopped = "killed"
                break
            outcome = self._execute(division, profile, action)
            step_results.append(outcome)
        if self.agent_status(division) == "awake":
            self._set_status(division, "sleeping")
        continued = self._maybe_continue_task(
            division, stopped, done_actions)
        audit.log(self.conn, division, "wake_done",
                  {"steps": steps, "stopped": stopped,
                   "actions": done_actions, "continued": continued})
        return {"steps": steps, "stopped": stopped,
                "actions": done_actions, "continued": continued}

    def _maybe_continue_task(self, division, stopped,
                             done_actions=None):
        """Bangunkan lagi agent yang kehabisan langkah di tengah task.

        Pilot tren gagal tiga hari karena satu bangun habis untuk
        fetch dan file hasil tidak pernah tertulis. Rem: maks 3
        lanjutan otomatis per task, sesudah itu task menunggu
        heartbeat atau Bos. Sleep tanpa aksi apa pun padahal task
        masih 'baru' juga dilanjutkan; sleep setelah delegasi atau
        kerja nyata adalah penantian sah, tidak diganggu. Task
        menunggu approval tidak diganggu.
        """
        if stopped not in ("max_steps", "sleep", "lane_error",
                           "invalid_action"):
            return None
        if stopped == "sleep" and done_actions not in (None, ["sleep"]):
            return None
        if self.kill_switch_on() or \
                self.agent_status(division) == "killed":
            return None
        active = [t for t in tasks.active_for(self.conn, division)
                  if t["status"] in ("baru", "jalan")]
        if stopped == "sleep":
            active = [t for t in active if t["status"] == "baru"]
        if not active:
            return None
        task = active[0]
        key = f"task_continuations:{task['id']}"
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        count = int(row["value"]) if row else 0
        limit = self.cfg.get("heartbeat", {}).get(
            "max_task_continuations", 3)
        if count >= limit:
            audit.log(self.conn, "system", "task_continuation_limit",
                      {"agent": division, "task": task["id"],
                       "count": count})
            return None
        self.conn.execute(
            "INSERT INTO kv(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(count + 1)))
        self.conn.commit()
        audit.log(self.conn, "system", "task_continuation",
                  {"agent": division, "task": task["id"],
                   "count": count + 1, "stopped": stopped})
        self.notify_agent(
            division,
            f"Lanjutkan task #{task['id']} \"{task['title']}\" sekarang. "
            f"Bangun sebelumnya berhenti ({stopped}) dan task belum "
            f"tertutup. Ini lanjutan otomatis {count + 1} dari {limit}. "
            f"Prioritas: tulis file hasil dari data yang sudah kamu "
            f"punya sebelum fetch tambahan, lalu update_task selesai "
            f"dengan result atau gagal dengan alasannya. Jangan sleep "
            f"sebelum task tertutup, kecuali menunggu approval Bos "
            f"atau input divisi lain yang benar-benar belum datang.\n\n"
            f"Instruksi task selengkapnya:\n"
            f"{(task.get('description') or '')[:2000]}")
        return task["id"]

    def _maybe_review_discussion_result(self, task):
        """Review moderator atas hasil task dari brief perusahaan.

        Brief Bos -> diskusi -> kesimpulan jadi task -> owner selesai.
        Moderator menilai hasil vs brief asli: cukup = laporan final
        ke Bos; kurang = SATU task revisi (tertaut balik lewat
        _pending_review). Maks 1x revisi; penyelesaian revisi memicu
        pemberitahuan final (laporan ke Bos, tanpa task baru).
        """
        disc = discussions.get_by_task(self.conn, task["id"])
        if not disc or not disc.get("brief_mode"):
            return None
        if disc.get("external_mode"):
            # Moderator adalah akun Muse eksternal: jangan notify_agent
            # (itu akan membangunkan lane internal bernama sama).
            # Tandai pending; discussion_wait moderator yang mengambil.
            key = f"disc_review_count:{disc['id']}"
            row = self.conn.execute(
                "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            count = int(row["value"]) if row else 0
            if count == 0:
                self.conn.execute(
                    "INSERT INTO kv(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=?",
                    (key, "1", "1"))
                self.conn.commit()
            self.conn.execute(
                "INSERT INTO kv(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=?",
                (f"disc_review_pending:{disc['id']}",
                 str(task["id"]), str(task["id"])))
            self.conn.commit()
            audit.log(self.conn, "system", "discussion_review",
                      {"discussion": disc["id"], "task": task["id"],
                       "external": True, "review_count": count + 1})
            return disc["id"]
        key = f"disc_review_count:{disc['id']}"
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        count = int(row["value"]) if row else 0
        header = (
            f"Review hasil diskusi #{disc['id']} (brief Bos). "
            f"Brief asli: {str(disc['topic'])[:1000]}\n"
            f"Task #{task['id']} \"{task['title']}\" oleh "
            f"{task['owner']} selesai dengan status "
            f"{task['status']}. Result: "
            f"{str(task.get('result') or '(tanpa result)')[:2000]}")
        if count >= 1:  # task revisi selesai: review terakhir = final
            self.notify_agent(
                disc["moderator"],
                header + "\n\nJatah review diskusi ini habis. "
                "Laporkan FINAL ke Bos via report: brief Bos, "
                "kesimpulan diskusi, task yang dijalankan, dan "
                "hasil akhirnya. Jangan buat task baru.")
        else:
            self.conn.execute(
                "INSERT INTO kv(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=?",
                (key, str(count + 1), str(count + 1)))
            self.conn.commit()
            self._pending_review[disc["moderator"]] = disc["id"]
            self.notify_agent(
                disc["moderator"],
                header + "\n\nNilai hasil ini terhadap brief asli. "
                "Bila sudah memenuhi: laporkan FINAL ke Bos via "
                "report (ringkasan diskusi, keputusan, hasil task, "
                "dan bukti/link file bila ada). Bila kurang: buat "
                "SATU task revisi untuk "
                f"{task['owner']} via create_task dengan kriteria "
                "perbaikan eksplisit terhadap brief, lalu report ke "
                "Bos bahwa revisi berjalan. Jangan kerjakan revisi "
                "sendiri.")
        audit.log(self.conn, "system", "discussion_review",
                  {"discussion": disc["id"], "task": task["id"],
                   "review_count": count + 1})
        return disc["id"]

    def _execute(self, division, profile, action):
        bcfg = self._budget_cfg(profile)
        if action.type == "send_message":
            to = action.params["to"]
            thread_id = action.params.get("thread_id")
            divisions = profiles.list_divisions(self.agents_dir)
            if thread_id is None and to not in divisions:
                return (f"Gagal: tujuan {to!r} bukan divisi. Ke Bos "
                        f"pakai aksi report.")
            if thread_id is not None:
                participants = bus.thread_participants(
                    self.conn, thread_id)
                if division not in participants:
                    return (f"Gagal: kamu bukan peserta thread "
                            f"{thread_id}. Buat thread baru bila perlu.")
                if to not in divisions and to not in ("bos", "manajer"):
                    return f"Gagal: tujuan {to!r} tidak dikenal."
            if not budget.try_consume_message(self.conn, division, bcfg):
                return "Gagal: budget pesan hari ini habis."
            try:
                if thread_id is None:
                    thread_id = bus.create_thread(
                        self.conn, division, action.params["title"],
                        [division, to])
                bus.send_message(
                    self.conn, thread_id, division, to, "chat",
                    action.params["body"],
                    max_turns=self.cfg["heartbeat"]["max_thread_turns"])
            except bus.ThreadClosed as e:
                budget.refund_message(self.conn, division, bcfg)
                return f"Gagal kirim: {e}. Thread ditutup, ringkas ke Bos bila penting."
            if to in divisions and to != division:
                self.wake(to, f"pesan dari {division}",
                          priority=llm.PRIO_TASK)
            return f"Pesan terkirim ke {to} di thread {thread_id}."
        if action.type == "create_task":
            owner = action.params["owner"]
            if owner not in profiles.list_divisions(self.agents_dir):
                return f"Gagal: divisi pemilik {owner!r} tidak ada."
            parent_id = action.params.get("parent_id")
            if parent_id is not None:
                parent = tasks.get(self.conn, parent_id)
                if parent is None or parent["owner"] != division:
                    return ("Gagal: parent_id harus task milikmu "
                            "sendiri.")
            try:
                task_id = tasks.create(
                    self.conn, action.params["title"],
                    action.params.get("description", ""), owner, division,
                    parent_id=parent_id, cfg=self.cfg.get("tasks"))
            except tasks.TaskRejected as e:
                return f"Gagal buat task: {e}"
            audit.log(self.conn, division, "create_task",
                      {"task": task_id, "owner": owner,
                       "title": str(action.params["title"])[:120]})
            pending_disc = self._pending_review.get(division)
            if pending_disc and owner != division:
                self._pending_review.pop(division, None)
                discussions.set_review_task(
                    self.conn, pending_disc, task_id)
                audit.log(self.conn, division,
                          "discussion_review_task",
                          {"discussion": pending_disc,
                           "task": task_id, "owner": owner})
            if owner != division:
                self.wake(owner, f"task dari {division}",
                          priority=llm.PRIO_TASK)
            return f"Task #{task_id} dibuat untuk {owner}."
        if action.type == "update_task":
            try:
                task = tasks.update(
                    self.conn, action.params["task_id"], division,
                    status=action.params["status"],
                    result=action.params.get("result"))
            except tasks.TaskRejected as e:
                return f"Gagal update task: {e}"
            audit.log(self.conn, division, "update_task",
                      {"task": task["id"], "status": task["status"]})
            if task["status"] in ("selesai", "gagal"):
                self._maybe_review_discussion_result(task)
            return f"Task #{task['id']} sekarang {task['status']}."
        if action.type == "request_approval":
            task_id = action.params.get("task_id")
            if task_id is not None:
                task = tasks.get(self.conn, task_id)
                if task is None or task["owner"] != division:
                    return ("Gagal: task_id harus task milikmu "
                            "sendiri.")
            try:
                approval_id = approvals.create(
                    self.conn, action.params["kind"],
                    action.params["title"], action.params["detail"],
                    action.params.get("recommendation", ""), division,
                    task_id=task_id,
                    expiry_hours=self.cfg.get("approvals", {}).get(
                        "expiry_hours", 24),
                    command=action.params.get("command"))
            except approvals.ApprovalRejected as e:
                return f"Gagal minta approval: {e}"
            audit.log(self.conn, division, "request_approval",
                      {"approval": approval_id,
                       "kind": action.params["kind"],
                       "title": str(action.params["title"])[:120]})
            if task_id:
                try:
                    tasks.update(self.conn, task_id, division,
                                 status="menunggu_approval")
                except tasks.TaskRejected:
                    pass
            return (f"Approval #{approval_id} menunggu keputusan Bos. "
                    f"Jangan jalankan langkah itu sebelum disetujui; "
                    f"kerjakan hal lain atau tidur.")
        if action.type == "tool":
            name = action.params.get("name", "")
            args = action.params.get("args") or {}
            safe_args = {k: (f"<{len(str(v))} char>"
                             if k == "content" else str(v)[:200])
                         for k, v in args.items()}
            audit.log(self.conn, division, "tool_call",
                      {"tool": name, "args": safe_args})
            result = tools.run_tool(self.cfg, division, name, args,
                                    conn=self.conn)
            return f"Hasil tool {name}:\n{result[:4000]}"
        if action.type == "start_discussion":
            divisions = profiles.list_divisions(self.agents_dir)
            participants = list(dict.fromkeys(
                action.params["participants"]))
            if division not in participants:
                participants.insert(0, division)
            unknown = [p for p in participants if p not in divisions]
            if unknown:
                return f"Gagal: divisi peserta tidak ada: {unknown}."
            try:
                discussion_id, _ = discussions.start(
                    self.conn, action.params["topic"], participants,
                    moderator=division,
                    rounds=action.params.get("rounds"),
                    created_by=division,
                    cfg=self.cfg.get("discussion"))
            except discussions.DiscussionRejected as e:
                return f"Gagal mulai diskusi: {e}"
            self.prompt_discussion_turn(discussion_id)
            return (f"Diskusi #{discussion_id} dimulai, peserta "
                    f"{', '.join(participants)}. Giliran bicara "
                    f"berjalan otomatis, kamu menutup sebagai "
                    f"moderator.")
        if action.type == "discuss_reply":
            try:
                disc, next_speaker = discussions.reply(
                    self.conn, action.params["discussion_id"], division,
                    action.params["body"])
            except discussions.DiscussionRejected as e:
                return f"Gagal menyampaikan pendapat: {e}"
            self.prompt_discussion_turn(disc["id"])
            if disc["status"] == "kesimpulan":
                return (f"Pendapat tercatat. Semua ronde diskusi "
                        f"#{disc['id']} selesai, moderator "
                        f"{disc['moderator']} menutup dengan "
                        f"kesimpulan.")
            return (f"Pendapat tercatat di diskusi #{disc['id']}, "
                    f"giliran pindah ke {next_speaker}.")
        if action.type == "discuss_conclude":
            task_owner = action.params.get("task_owner")
            if task_owner and task_owner not in \
                    profiles.list_divisions(self.agents_dir):
                return f"Gagal: divisi task_owner {task_owner!r} tidak ada."
            try:
                disc, task_id = discussions.conclude(
                    self.conn, action.params["discussion_id"], division,
                    action.params["conclusion"],
                    task_owner=task_owner,
                    task_title=action.params.get("task_title"),
                    task_cfg=self.cfg.get("tasks"))
            except (discussions.DiscussionRejected,
                    tasks.TaskRejected) as e:
                return f"Gagal menutup diskusi: {e}"
            if task_id:
                audit.log(self.conn, division, "create_task",
                          {"task": task_id, "owner": task_owner,
                           "via": f"diskusi #{disc['id']}"})
                if task_owner != division:
                    self.wake(task_owner,
                              f"task dari diskusi #{disc['id']}",
                              priority=llm.PRIO_TASK)
                return (f"Diskusi #{disc['id']} selesai, kesimpulan "
                        f"tercatat, task #{task_id} dibuat untuk "
                        f"{task_owner}.")
            return (f"Diskusi #{disc['id']} selesai, kesimpulan "
                    f"tercatat untuk Bos.")
        if action.type == "report":
            if not budget.try_consume_message(self.conn, division, bcfg):
                return "Gagal: budget pesan hari ini habis, laporan ditahan."
            thread_id = self._report_thread(division)
            bus.send_message(
                self.conn, thread_id, division, "bos", "report",
                f"{action.params['title']}\n\n{action.params['body']}",
                max_turns=self.cfg["heartbeat"]["max_thread_turns"])
            return "Laporan terkirim ke Bos."
        if action.type == "update_memory":
            path = os.path.join(self.agents_dir, division, "MEMORY.md")
            stamp = datetime.now(WIB).strftime("%Y-%m-%d %H:%M WIB")
            entry = f"\n- [{stamp}] {action.params['append']}\n"
            current = os.path.getsize(path) if os.path.exists(path) else 0
            if current + len(entry.encode()) > MAX_MEMORY_FILE:
                return "Gagal: MEMORY.md penuh, ringkas dulu lewat laporan ke Bos."
            with open(path, "a", encoding="utf-8") as f:
                f.write(entry)
            return "Memory diperbarui."
        return f"Aksi {action.type} tidak dikenal."

    def _report_thread(self, division):
        key = f"report_thread:{division}"
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        if row:
            return int(row["value"])
        thread_id = bus.create_thread(
            self.conn, division, f"Laporan {division}", [division])
        self.conn.execute(
            "INSERT INTO kv(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(thread_id)))
        self.conn.commit()
        return thread_id
