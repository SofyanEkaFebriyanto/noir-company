#!/usr/bin/env python3
"""Noir Company server: HTTP API + UI statis + scheduler + antrian LLM."""
import json
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from core import (approvals, audit, auth, budget, bus, db, discussions,
                  executor, goals, heartbeat, llm, mcp, profiles, tasks,
                  telegram)

ROOT = os.path.dirname(os.path.abspath(__file__))


class App:
    def __init__(self, cfg):
        self.cfg = cfg
        self.conn = db.connect(cfg["db_path"])
        db.init_schema(self.conn)
        policy_path = cfg.get("policy_path", "POLICY.md")
        if not os.path.isabs(policy_path):
            policy_path = os.path.join(ROOT, policy_path)
        self.policy_text = ""
        if os.path.exists(policy_path):
            with open(policy_path, encoding="utf-8") as f:
                self.policy_text = f.read()
        self.queue = llm.LLMQueue(cfg, self.conn)
        self.scheduler = heartbeat.Scheduler(
            self.conn, cfg, self.queue, cfg["agents_dir"], self.policy_text)
        self.rate_limiter = auth.RateLimiter(
            cfg["auth"].get("rate_limit_per_minute", 120))
        for division in profiles.list_divisions(cfg["agents_dir"]):
            self.scheduler._ensure_agent_row(division)
        # Rekonsiliasi restart: status awake dari proses lama tidak nyata.
        self.conn.execute(
            "UPDATE agents SET status='sleeping' WHERE status='awake'")
        self.conn.commit()
        self.telegram = telegram.build_gateway(self)

    def start(self):
        self.queue.start()
        self.scheduler.start()
        if self.telegram:
            self.telegram.start()
        for division in profiles.list_divisions(self.cfg["agents_dir"]):
            if bus.inbox(self.conn, division):
                self.scheduler.wake(division, "inbox dari sebelum restart",
                                    priority=llm.PRIO_TASK)

    def stop(self):
        if self.telegram:
            self.telegram.stop()
        self.scheduler.stop()
        self.queue.stop()

    # ---------- data untuk API ----------

    def agents_view(self):
        out = []
        for division in profiles.list_divisions(self.cfg["agents_dir"]):
            try:
                profile = profiles.load_profile(
                    self.cfg["agents_dir"], division)
            except Exception:
                out.append({"id": division, "division": division,
                            "name": division, "status": "profile_error",
                            "active_v1": False,
                            "budget": {"llm_calls": 0, "messages": 0},
                            "budget_cap": 0})
                continue
            bcfg = self.scheduler._budget_cfg(profile)
            out.append({
                "id": division,
                "division": division,
                "name": profile.name,
                "status": self.scheduler.agent_status(division),
                "active_v1": bool(profile.config.get("active_v1")),
                "budget": budget.remaining(self.conn, division, bcfg),
                "budget_cap": bcfg["llm_calls_per_agent_day"],
                "lane_model": llm.lane_for(self.cfg, division).get(
                    "model", ""),
            })
        return out

    def status_view(self):
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM threads WHERE status='open'"
        ).fetchone()
        return {
            "ok": True,
            "kill_switch": self.scheduler.kill_switch_on(),
            "queue_pending": self.queue.pending(),
            "agents": self.agents_view(),
            "open_threads": row["c"],
            "exec_active": executor.active(),
            "exec_allowlist": (self.cfg.get("exec") or {}).get(
                "allowlist") or [],
        }


def _harden_process():
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
    except Exception:
        pass


def build_app(cfg):
    """Bangun app + HTTP server (belum serve). Untuk test dan main."""
    _harden_process()
    app = App(cfg)
    app.start()
    httpd = ThreadingHTTPServer(
        (cfg.get("host", "127.0.0.1"), cfg.get("port", 8096)),
        make_handler(app))
    return app, httpd


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30
        MAX_BODY = 64 * 1024

        def log_message(self, fmt, *args):
            pass

        # ---------- util ----------

        def _send(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            # Cap sebelum baca dan sebelum auth: endpoint ini publik.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > self.MAX_BODY:
                return None
            if not length:
                return {}
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return {}
            return data if isinstance(data, dict) else {}

        def _scope(self):
            return auth.check(app.cfg, self.headers.get("Authorization"))

        def _guard(self, scopes):
            """Return scope bila lolos; kirim error dan return None bila tidak.

            Rate limit dicek sebelum auth dengan bucket terpisah untuk
            token tidak valid, supaya brute force tertahan tanpa mengunci
            bucket Bos/manajer yang sah. Di belakang tunnel semua klien
            terlihat 127.0.0.1, jadi scope adalah pembeda bucket.
            """
            scope = self._scope()
            key = f"{self.client_address[0]}:{scope or 'unauth'}"
            if not app.rate_limiter.allow(key):
                self._send(429, {"error": "rate limit"})
                return None
            if scope is None:
                self._send(401, {"error": "token tidak valid"})
                return None
            if scope in scopes:
                return scope
            if "divisi" in scopes and scope.startswith("divisi:"):
                return scope
            self._send(403, {"error": f"scope {scope} tidak boleh"})
            return None

        # ---------- routing ----------

        def do_GET(self):
            try:
                self._get()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                try:
                    self._send(500, {"error": "kesalahan server"})
                except Exception:
                    pass

        def _get(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            if path == "/api/health":
                return self._send(200, {
                    "ok": True,
                    "agents": len(profiles.list_divisions(
                        app.cfg["agents_dir"])),
                    "lane": ("live" if any(
                        lane.get("url") != "mock://"
                        for lane in [app.cfg["lane"]] + list(
                            (app.cfg.get("lanes") or {}).values()))
                        else "mock"),
                    "queue_pending": app.queue.pending()})
            if path == "/" or path.startswith("/static/"):
                return self._serve_static(path)
            scope = self._guard({"bos", "manajer"})
            if scope is None:
                return
            if path == "/api/status":
                view = app.status_view()
                view["scope"] = scope
                if scope != "bos":
                    view["exec_active"] = []
                return self._send(200, view)
            if path == "/api/agents":
                return self._send(200, {"agents": app.agents_view()})
            m = re.fullmatch(r"/api/agents/([\w-]+)/profile", path)
            if m:
                if m.group(1) not in profiles.list_divisions(
                        app.cfg["agents_dir"]):
                    return self._send(404, {"error": "divisi tidak ada"})
                return self._send(200, mcp.profile_view(app, m.group(1)))
            m = re.fullmatch(r"/api/tasks/(\d+)/report", path)
            if m:
                report = mcp.task_report_view(app, int(m.group(1)))
                if report is None:
                    return self._send(404, {"error": "task tidak ada"})
                return self._send(200, report)
            if path == "/api/threads":
                return self._send(200, {"threads": bus.list_threads(app.conn)})
            m = re.fullmatch(r"/api/threads/(\d+)", path)
            if m:
                thread_id = int(m.group(1))
                return self._send(200, {
                    "thread_id": thread_id,
                    "participants": bus.thread_participants(
                        app.conn, thread_id),
                    "messages": bus.thread_messages(app.conn, thread_id)})
            if path == "/api/tasks":
                q = parse_qs(parsed.query)
                return self._send(200, {"tasks": tasks.list_tasks(
                    app.conn, status=q.get("status", [None])[0],
                    owner=q.get("owner", [None])[0])})
            m = re.fullmatch(r"/api/tasks/(\d+)", path)
            if m:
                task = tasks.get(app.conn, int(m.group(1)))
                if task is None:
                    return self._send(404, {"error": "task tidak ada"})
                return self._send(200, {"task": task})
            if path == "/api/approvals":
                return self._send(200, {
                    "approvals": approvals.list_recent(app.conn)})
            if path == "/api/goals":
                return self._send(200, {
                    "goals": goals.list_goals(app.conn)})
            if path == "/api/discussions":
                out = []
                for disc in discussions.list_discussions(app.conn):
                    disc["current_speaker"] = \
                        discussions.current_speaker(disc)
                    out.append(disc)
                return self._send(200, {"discussions": out})
            m = re.fullmatch(r"/api/discussions/(\d+)", path)
            if m:
                disc = discussions.get(app.conn, int(m.group(1)))
                if disc is None:
                    return self._send(404,
                                      {"error": "diskusi tidak ada"})
                disc["current_speaker"] = \
                    discussions.current_speaker(disc)
                return self._send(200, {
                    "discussion": disc,
                    "messages": bus.thread_messages(
                        app.conn, disc["thread_id"])})
            if path == "/api/audit":
                try:
                    n = int(parse_qs(parsed.query).get("n", ["50"])[0])
                except ValueError:
                    return self._send(400, {"error": "n harus angka"})
                n = max(1, min(200, n))
                return self._send(200, {"audit": audit.recent(app.conn, n)})
            return self._send(404, {"error": "tidak ditemukan"})

        def do_POST(self):
            try:
                self._post()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                try:
                    self._send(500, {"error": "kesalahan server"})
                except Exception:
                    pass

        def _post(self):
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/mcp":
                self.connection.settimeout(120)
                return self._post_mcp()
            body = self._body()
            if body is None:
                return self._send(413, {"error": "body terlalu besar"})
            if path in ("/api/threads",) or \
                    re.fullmatch(r"/api/threads/\d+/message", path):
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                return self._post_message(path, scope, body)
            if path == "/api/briefs":
                # Brief Bos untuk perusahaan: peserta dipilih adaptif,
                # diskusi berfase, kesimpulan wajib jadi task, lalu
                # moderator me-review hasilnya sebelum laporan final.
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                try:
                    discussion_id, plan = discussions.start_brief(
                        app.conn, body.get("brief", ""),
                        app.cfg["agents_dir"], created_by=scope,
                        cfg=app.cfg.get("discussion"))
                except discussions.DiscussionRejected as e:
                    return self._send(400, {"error": str(e)})
                speaker = app.scheduler.prompt_discussion_turn(
                    discussion_id)
                return self._send(201, {
                    "discussion_id": discussion_id,
                    "moderator": plan["moderator"],
                    "participants": plan["participants"],
                    "rounds": plan["rounds"],
                    "scores": plan["scores"],
                    "current_speaker": speaker})
            if path == "/api/discussions":
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                participants = body.get("participants")
                divisions = profiles.list_divisions(
                    app.cfg["agents_dir"])
                if not isinstance(participants, list) or \
                        not all(isinstance(p, str)
                                for p in participants):
                    return self._send(400, {
                        "error": "participants harus daftar divisi"})
                unknown = [p for p in participants
                           if p not in divisions]
                if unknown:
                    return self._send(400, {
                        "error": f"divisi peserta tidak ada: {unknown}"})
                moderator = body.get("moderator")
                if moderator is not None and moderator not in divisions:
                    return self._send(400,
                                      {"error": "moderator tidak ada"})
                try:
                    discussion_id, _ = discussions.start(
                        app.conn, body.get("topic", ""), participants,
                        moderator=moderator,
                        rounds=body.get("rounds"),
                        created_by=scope,
                        cfg=app.cfg.get("discussion"))
                except discussions.DiscussionRejected as e:
                    return self._send(400, {"error": str(e)})
                speaker = app.scheduler.prompt_discussion_turn(
                    discussion_id)
                return self._send(201, {
                    "discussion_id": discussion_id,
                    "current_speaker": speaker})
            m = re.fullmatch(r"/api/discussions/(\d+)/(close|wake)",
                             path)
            if m:
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                discussion_id = int(m.group(1))
                if m.group(2) == "wake":
                    speaker = app.scheduler.prompt_discussion_turn(
                        discussion_id)
                    if speaker is None:
                        return self._send(409, {
                            "error": "diskusi tidak ada atau sudah "
                                     "tidak berjalan"})
                    return self._send(200, {
                        "discussion_id": discussion_id,
                        "current_speaker": speaker})
                try:
                    disc = discussions.close(
                        app.conn, discussion_id, scope)
                except discussions.DiscussionRejected as e:
                    return self._send(409, {"error": str(e)})
                return self._send(200, {"discussion": disc})
            if path == "/api/goals":
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                try:
                    goal_id = goals.create(
                        app.conn, body.get("title", ""),
                        body.get("detail", ""), scope)
                except goals.GoalRejected as e:
                    return self._send(400, {"error": str(e)})
                audit.log(app.conn, scope, "create_goal",
                          {"goal": goal_id})
                return self._send(201, {"goal_id": goal_id})
            m = re.fullmatch(r"/api/goals/(\d+)/status", path)
            if m:
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                try:
                    goal = goals.set_status(
                        app.conn, int(m.group(1)),
                        body.get("status", ""))
                except goals.GoalRejected as e:
                    return self._send(400, {"error": str(e)})
                audit.log(app.conn, scope, "goal_status",
                          {"goal": goal["id"],
                           "status": goal["status"]})
                return self._send(200, {"goal": goal})
            if path == "/api/tasks":
                scope = self._guard({"bos", "manajer"})
                if scope is None:
                    return
                owner = body.get("owner")
                if owner not in profiles.list_divisions(
                        app.cfg["agents_dir"]):
                    return self._send(400,
                                      {"error": "divisi pemilik tidak ada"})
                try:
                    task_id = tasks.create(
                        app.conn, body.get("title", ""),
                        body.get("description", ""), owner, scope,
                        cfg=app.cfg.get("tasks"))
                except tasks.TaskRejected as e:
                    return self._send(400, {"error": str(e)})
                audit.log(app.conn, scope, "create_task",
                          {"task": task_id, "owner": owner})
                app.scheduler.wake(
                    owner, "task baru",
                    priority=llm.PRIO_BOS if scope == "bos"
                    else llm.PRIO_TASK)
                return self._send(201, {"task_id": task_id})
            m = re.fullmatch(r"/api/approvals/(\d+)/decide", path)
            if m:
                scope = self._guard({"bos"})
                if scope is None:
                    return
                try:
                    approval = approvals.decide(
                        app.conn, int(m.group(1)),
                        body.get("decision", ""), "bos",
                        note=body.get("note", ""))
                except approvals.ApprovalClosed as e:
                    return self._send(409, {"error": str(e)})
                except approvals.ApprovalRejected as e:
                    return self._send(400, {"error": str(e)})
                audit.log(app.conn, "bos", "decide_approval",
                          {"approval": approval["id"],
                           "decision": approval["status"]})
                app.scheduler.on_approval_decided(approval)
                return self._send(200, {"approval": approval})
            m = re.fullmatch(r"/api/tasks/(\d+)/update", path)
            if m:
                scope = self._guard({"bos"})
                if scope is None:
                    return
                try:
                    task = tasks.update(
                        app.conn, int(m.group(1)), "bos",
                        status=body.get("status"),
                        result=body.get("result"))
                except tasks.TaskRejected as e:
                    return self._send(409, {"error": str(e)})
                audit.log(app.conn, "bos", "update_task",
                          {"task": task["id"], "status": task["status"]})
                return self._send(200, {"task": task})
            scope = self._guard({"bos"})
            if scope is None:
                return
            if path == "/api/kill-switch":
                if body.get("on"):
                    app.scheduler.kill(None)
                else:
                    app.scheduler.revive(None)
                return self._send(200, {
                    "kill_switch": app.scheduler.kill_switch_on()})
            m = re.fullmatch(r"/api/agents/([\w-]+)/(wake|kill|revive|topup)",
                             path)
            if m:
                division, verb = m.group(1), m.group(2)
                if division not in profiles.list_divisions(
                        app.cfg["agents_dir"]):
                    return self._send(404, {"error": "divisi tidak ada"})
                if verb == "wake":
                    app.scheduler.wake(division, "bos",
                                       priority=llm.PRIO_BOS)
                elif verb == "kill":
                    app.scheduler.kill(division)
                elif verb == "revive":
                    app.scheduler.revive(division)
                elif verb == "topup":
                    try:
                        extra = int(body.get("extra_llm", 10))
                    except (TypeError, ValueError):
                        return self._send(400,
                                          {"error": "extra_llm harus angka"})
                    if not 1 <= extra <= 1000:
                        return self._send(
                            400, {"error": "extra_llm harus 1-1000"})
                    budget.top_up(app.conn, division, extra)
                    audit.log(app.conn, "bos", "top_up",
                              {"agent": division, "extra": extra})
                return self._send(200, {"ok": True, "agent": division,
                                        "verb": verb})
            return self._send(404, {"error": "tidak ditemukan"})

        def _post_mcp(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > self.MAX_BODY:
                return self._send(413, {"error": "body terlalu besar"})
            scope = self._guard({"bos", "manajer", "divisi"})
            if scope is None:
                return
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                payload = None
            response = mcp.handle(app, scope, payload)
            if response is None:
                return self._send(202, {})
            return self._send(200, response)

        def _post_message(self, path, scope, body):
            sender = scope
            priority = llm.PRIO_BOS if scope == "bos" else llm.PRIO_TASK
            reason = "bos" if scope == "bos" else "brief manajer"
            if path == "/api/threads":
                to = body.get("to")
                if to not in profiles.list_divisions(app.cfg["agents_dir"]):
                    return self._send(400, {"error": "divisi tujuan tidak ada"})
                thread_id = bus.create_thread(
                    app.conn, sender, body.get("title", "Brief"),
                    [to])
                bus.send_message(app.conn, thread_id, sender, to, "chat",
                                 body.get("body", ""))
                app.scheduler.wake(to, reason, priority=priority)
                return self._send(200, {"thread_id": thread_id})
            thread_id = int(re.fullmatch(
                r"/api/threads/(\d+)/message", path).group(1))
            participants = bus.thread_participants(app.conn, thread_id)
            if not participants:
                return self._send(404, {"error": "thread tidak ada"})
            for agent_id in participants:
                try:
                    bus.send_message(app.conn, thread_id, sender, agent_id,
                                     "chat", body.get("body", ""))
                except bus.ThreadClosed:
                    return self._send(409, {"error": "thread tertutup"})
                app.scheduler.wake(agent_id, reason, priority=priority)
            return self._send(200, {"thread_id": thread_id,
                                    "notified": participants})

        def _serve_static(self, path):
            rel = "index.html" if path == "/" else path[len("/static/"):]
            static_root = os.path.realpath(os.path.join(ROOT, "static"))
            full = os.path.realpath(os.path.join(static_root, rel))
            if not full.startswith(static_root + os.sep) or \
                    not os.path.isfile(full):
                return self._send(404, {"error": "tidak ditemukan"})
            with open(full, "rb") as f:
                data = f.read()
            ctype = mimetypes.guess_type(full)[0] or "text/plain"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            # Tanpa header ini Cloudflare memakai TTL default 4 jam
            # untuk .css/.js dan menyajikan aset lama pasca-deploy.
            # HTML selalu revalidasi; aset (direferensikan berversi
            # ?v=N di index.html) boleh dicache 1 jam.
            if path == "/":
                self.send_header("Cache-Control", "no-cache")
            else:
                self.send_header(
                    "Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(data)

    return Handler


def main():
    cfg = db.load_config(os.path.join(ROOT, "config.json"))
    cfg["company_root"] = ROOT
    if not os.path.isabs(cfg["db_path"]):
        cfg["db_path"] = os.path.join(ROOT, cfg["db_path"])
    if not os.path.isabs(cfg["agents_dir"]):
        cfg["agents_dir"] = os.path.join(ROOT, cfg["agents_dir"])
    app, httpd = build_app(cfg)
    print(f"Noir Company jalan di {cfg.get('host')}:{cfg.get('port')}",
          flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()


if __name__ == "__main__":
    main()
