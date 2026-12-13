"""Endpoint MCP Noir Company: JSON-RPC 2.0 over HTTP, tanpa sesi.

Tool memetakan ke jalur internal yang sama dengan REST. Scope token
menentukan daftar tool: decide_approval hanya terdaftar untuk Bos,
jadi manajer tidak bisa melewati gerbang approval lewat MCP.
"""
import json

from core import approvals, audit, bus, discussions, llm, profiles, tasks

PROTOCOL_VERSION = "2025-03-26"

_TOOLS = [
    ("company_status", "Ringkasan perusahaan: agent, budget, task "
     "terbuka, approval menunggu.", {}),
    ("list_agents", "Daftar kepala divisi beserta status dan budget.",
     {}),
    ("agent_profile", "Profil kepala divisi (identitas dan jiwa, "
     "tanpa memory).",
     {"division": {"type": "string"}}),
    ("brief_agent", "Kirim task/brief ke kepala divisi dan "
     "bangunkan dia.",
     {"division": {"type": "string"}, "title": {"type": "string"},
      "description": {"type": "string"}}),
    ("read_thread", "Baca pesan satu thread.",
     {"thread_id": {"type": "integer"}}),
    ("list_tasks", "Daftar task, bisa difilter status dan owner.",
     {"status": {"type": "string"}, "owner": {"type": "string"}}),
    ("task_report", "Laporan satu task beserta audit terkait.",
     {"task_id": {"type": "integer"}}),
    ("list_approvals", "Antrian approval (baca saja).", {}),
    ("start_discussion", "Mulai diskusi internal antar kepala "
     "divisi: peserta bicara bergiliran per ronde, moderator "
     "menutup dengan kesimpulan yang bisa jadi task.",
     {"topic": {"type": "string"},
      "participants": {"type": "array", "items": {"type": "string"}},
      "moderator": {"type": "string"},
      "rounds": {"type": "integer"}}),
    ("brief_company", "Kirim brief ke perusahaan: peserta dipilih "
     "adaptif dari divisi aktif, berdiskusi proposal lalu kritik, "
     "moderator menyimpulkan jadi task dan me-review hasilnya "
     "sebelum laporan final. Bos cukup memberi brief.",
     {"brief": {"type": "string"}}),
    ("list_discussions", "Daftar diskusi internal beserta status "
     "dan giliran bicara saat ini.", {}),
    ("discussion_report", "Satu diskusi beserta transkripnya.",
     {"discussion_id": {"type": "integer"}}),
    ("discussion_speak", "Kirim pendapatmu ke diskusi eksternal saat "
     "giliranmu. Identitas diambil dari token divisimu.",
     {"discussion_id": {"type": "integer"},
      "body": {"type": "string"}}),
    ("discussion_read", "Baca transkrip diskusi eksternal yang kamu "
     "ikuti.", {"discussion_id": {"type": "integer"}}),
    ("discussion_conclude", "Tutup diskusi sebagai moderator; wajib "
     "task_owner + task_title untuk brief.",
     {"discussion_id": {"type": "integer"},
      "conclusion": {"type": "string"},
      "task_owner": {"type": "string"},
      "task_title": {"type": "string"}}),
    ("my_tasks", "Task yang ditugaskan ke divisimu.", {}),
    ("task_update", "Ubah status + result task milik divisimu.",
     {"task_id": {"type": "integer"}, "status": {"type": "string"},
      "result": {"type": "string"}}),
    ("decide_approval", "Setuju/tolak approval. Hanya Bos.",
     {"approval_id": {"type": "integer"},
      "decision": {"type": "string"}, "note": {"type": "string"}}),
]
_BOS_ONLY = {"decide_approval"}
_DIVISION_TOOLS = {"discussion_speak", "discussion_read",
                   "discussion_conclude", "my_tasks", "task_update"}


def _division_of(scope):
    if isinstance(scope, str) and scope.startswith("divisi:"):
        return scope.split(":", 1)[1]
    return None


def tool_defs(scope):
    if _division_of(scope) is not None:
        return [{"name": name, "description": desc,
                 "inputSchema": {"type": "object", "properties": props}}
                for name, desc, props in _TOOLS
                if name in _DIVISION_TOOLS]
    return [{"name": name, "description": desc,
             "inputSchema": {"type": "object", "properties": props}}
            for name, desc, props in _TOOLS
            if scope == "bos" or name not in _BOS_ONLY]


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


def _result(req_id, value):
    return {"jsonrpc": "2.0", "id": req_id, "result": value}


def _tool_text(value, is_error=False):
    return {"content": [{"type": "text",
                         "text": json.dumps(value, ensure_ascii=False)}],
            "isError": is_error}


def handle(app, scope, payload):
    if not isinstance(payload, dict) or \
            payload.get("jsonrpc") != "2.0" or \
            not isinstance(payload.get("method"), str):
        return _error(None, -32600, "Invalid Request")
    req_id = payload.get("id")
    method = payload["method"]
    params = payload.get("params", {})
    if not isinstance(params, dict):
        return _error(req_id, -32602, "params harus objek")
    if "id" not in payload:
        # notification JSON-RPC: tidak dieksekusi sebagai request,
        # tidak dibalas
        return None
    if method == "initialize":
        return _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "noir-company", "version": "3.0"}})
    if method == "ping":
        return _result(req_id, {})
    if method == "tools/list":
        return _result(req_id, {"tools": tool_defs(scope)})
    if method == "tools/call":
        return _call(app, scope, req_id, params)
    return _error(req_id, -32601, f"Method tidak dikenal: {method}")


def _call(app, scope, req_id, params):
    name = params.get("name")
    args = params.get("arguments", {})
    if not isinstance(args, dict):
        return _error(req_id, -32602, "arguments harus objek")
    known = {t["name"] for t in tool_defs(scope)}
    if name not in known:
        return _result(req_id, _tool_text(
            {"error": f"tool {name!r} tidak tersedia untuk scope "
                      f"{scope}"}, is_error=True))
    audit.log(app.conn, scope, "mcp_call", {"tool": name})
    try:
        value = _dispatch(app, scope, name, args)
    except _ToolError as e:
        return _result(req_id, _tool_text({"error": str(e)},
                                          is_error=True))
    return _result(req_id, _tool_text(value))


class _ToolError(Exception):
    pass


def _int_arg(args, key):
    value = args.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError(f"{key} harus integer")
    return value


def _str_arg(args, key, required=False):
    value = args.get(key)
    if value is None:
        if required:
            raise _ToolError(f"{key} wajib diisi")
        return None
    if not isinstance(value, str):
        raise _ToolError(f"{key} harus string")
    return value


def _require_division(app, division):
    if division not in profiles.list_divisions(app.cfg["agents_dir"]):
        raise _ToolError(f"divisi {division!r} tidak ada")
    return division


def profile_view(app, division):
    profile = profiles.load_profile(app.cfg["agents_dir"], division)
    return {"division": division, "name": profile.name,
            "identity": profile.identity[:4000],
            "soul": profile.soul[:4000],
            "skills": sorted(profile.skills),
            "config": {k: profile.config.get(k) for k in
                       ("active_v1", "heartbeat_hours")}}


def task_report_view(app, task_id):
    task = tasks.get(app.conn, task_id)
    if task is None:
        return None
    related = [r for r in audit.recent(app.conn, 200)
               if isinstance(r.get("detail"), dict)
               and r["detail"].get("task") == task["id"]]
    return {"task": task, "audit": related}


def _dispatch(app, scope, name, args):
    conn = app.conn
    division = _division_of(scope)
    if division is not None:
        if name == "discussion_speak":
            disc_id = _int_arg(args, "discussion_id")
            body = _str_arg(args, "body", required=True)
            try:
                disc, _ = discussions.reply(conn, disc_id, division, body)
            except discussions.DiscussionRejected as e:
                raise _ToolError(str(e))
            return {"discussion_id": disc_id, "status": disc["status"],
                    "current_speaker": discussions.current_speaker(disc)}
        if name == "discussion_read":
            disc = discussions.get(conn, _int_arg(args, "discussion_id"))
            if disc is None:
                raise _ToolError("diskusi tidak ada")
            if division not in disc["participants"]:
                raise _ToolError("kamu bukan peserta diskusi ini")
            return {"discussion": disc,
                    "messages": discussions.transcript(conn, disc)}
        if name == "discussion_conclude":
            oid = _int_arg(args, "discussion_id")
            try:
                disc, task_id = discussions.conclude(
                    conn, oid, division,
                    _str_arg(args, "conclusion", required=True),
                    task_owner=_str_arg(args, "task_owner"),
                    task_title=_str_arg(args, "task_title"),
                    task_cfg=app.cfg.get("tasks"))
            except discussions.DiscussionRejected as e:
                raise _ToolError(str(e))
            return {"discussion": disc, "task_id": task_id}
        if name == "my_tasks":
            return {"tasks": tasks.list_tasks(
                conn, status=_str_arg(args, "status"), owner=division)}
        if name == "task_update":
            tid = _int_arg(args, "task_id")
            try:
                task = tasks.update(
                    conn, tid, division,
                    status=_str_arg(args, "status", required=True),
                    result=_str_arg(args, "result") or "")
            except tasks.TaskRejected as e:
                raise _ToolError(str(e))
            return {"task": task}
        raise _ToolError(f"tool {name!r} tidak tersedia untuk divisi")
    if name == "company_status":
        view = app.status_view()
        if scope != "bos":
            view["exec_active"] = []
        open_tasks = [t for t in tasks.list_tasks(conn)
                      if t["status"] not in ("selesai", "gagal")]
        pending = [a for a in approvals.list_recent(conn)
                   if a["status"] == "pending"]
        view["open_tasks"] = len(open_tasks)
        view["pending_approvals"] = len(pending)
        view["scope"] = scope
        return view
    if name == "list_agents":
        return {"agents": app.agents_view()}
    if name == "agent_profile":
        division = _require_division(
            app, _str_arg(args, "division", required=True))
        return profile_view(app, division)
    if name == "brief_agent":
        division = _require_division(
            app, _str_arg(args, "division", required=True))
        title = (_str_arg(args, "title", required=True) or "").strip()
        if not title:
            raise _ToolError("title wajib diisi")
        try:
            task_id = tasks.create(
                conn, title, str(args.get("description") or ""),
                division, scope, cfg=app.cfg.get("tasks"))
        except tasks.TaskRejected as e:
            raise _ToolError(str(e))
        audit.log(conn, scope, "create_task",
                  {"task": task_id, "owner": division, "via": "mcp"})
        app.scheduler.wake(
            division, "task baru",
            priority=llm.PRIO_BOS if scope == "bos" else llm.PRIO_TASK)
        return {"task_id": task_id, "owner": division}
    if name == "read_thread":
        thread_id = _int_arg(args, "thread_id")
        participants = bus.thread_participants(conn, thread_id)
        if not participants:
            raise _ToolError(f"thread {thread_id} tidak ada")
        return {"thread_id": thread_id, "participants": participants,
                "messages": bus.thread_messages(conn, thread_id)}
    if name == "list_tasks":
        return {"tasks": tasks.list_tasks(
            conn, status=_str_arg(args, "status"),
            owner=_str_arg(args, "owner"))}
    if name == "task_report":
        report = task_report_view(app, _int_arg(args, "task_id"))
        if report is None:
            raise _ToolError(f"task {args.get('task_id')} tidak ada")
        return report
    if name == "list_approvals":
        return {"approvals": approvals.list_recent(conn)}
    if name == "start_discussion":
        participants = args.get("participants")
        if not isinstance(participants, list) or \
                not all(isinstance(p, str) for p in participants):
            raise _ToolError("participants harus daftar nama divisi")
        for p in participants:
            _require_division(app, p)
        moderator = _str_arg(args, "moderator")
        if moderator is not None:
            _require_division(app, moderator)
        rounds = args.get("rounds")
        if rounds is not None and (isinstance(rounds, bool)
                                   or not isinstance(rounds, int)):
            raise _ToolError("rounds harus integer")
        try:
            discussion_id, _ = discussions.start(
                conn, _str_arg(args, "topic", required=True),
                participants, moderator=moderator, rounds=rounds,
                created_by=scope, cfg=app.cfg.get("discussion"))
        except discussions.DiscussionRejected as e:
            raise _ToolError(str(e))
        speaker = app.scheduler.prompt_discussion_turn(discussion_id)
        return {"discussion_id": discussion_id,
                "current_speaker": speaker}
    if name == "brief_company":
        try:
            discussion_id, plan = discussions.start_brief(
                conn, _str_arg(args, "brief", required=True),
                app.cfg["agents_dir"], created_by=scope,
                cfg=app.cfg.get("discussion"))
        except discussions.DiscussionRejected as e:
            raise _ToolError(str(e))
        speaker = app.scheduler.prompt_discussion_turn(discussion_id)
        return {"discussion_id": discussion_id,
                "moderator": plan["moderator"],
                "participants": plan["participants"],
                "rounds": plan["rounds"],
                "scores": plan["scores"],
                "current_speaker": speaker}
    if name == "list_discussions":
        out = []
        for disc in discussions.list_discussions(conn):
            disc["current_speaker"] = discussions.current_speaker(disc)
            out.append(disc)
        return {"discussions": out}
    if name == "discussion_report":
        disc = discussions.get(
            conn, _int_arg(args, "discussion_id"))
        if disc is None:
            raise _ToolError(
                f"diskusi {args.get('discussion_id')} tidak ada")
        disc["current_speaker"] = discussions.current_speaker(disc)
        return {"discussion": disc,
                "messages": bus.thread_messages(
                    conn, disc["thread_id"])}
    if name == "decide_approval":
        # scope bos sudah dijamin daftar tool; cek ulang sebagai pagar
        if scope != "bos":
            raise _ToolError("hanya Bos yang bisa memutuskan approval")
        try:
            approval = approvals.decide(
                conn, _int_arg(args, "approval_id"),
                _str_arg(args, "decision", required=True), "bos",
                note=_str_arg(args, "note") or "")
        except (approvals.ApprovalClosed,
                approvals.ApprovalRejected, TypeError, ValueError) as e:
            raise _ToolError(str(e))
        audit.log(conn, "bos", "decide_approval",
                  {"approval": approval["id"],
                   "decision": approval["status"], "via": "mcp"})
        app.scheduler.on_approval_decided(approval)
        return {"approval": approval}
    raise _ToolError(f"tool {name!r} belum diimplementasikan")
