"""Parser dan validator aksi terstruktur agent.

Agent menjawab tiap langkah dengan satu blok JSON. Fase 0 hanya
mengizinkan empat tipe aksi; tipe lain ditolak sebelum eksekusi.
"""
import json
import re
from dataclasses import dataclass

ACTION_TYPES = {"send_message", "report", "update_memory",
                "sleep", "create_task", "update_task",
                "tool", "request_approval",
                "start_discussion", "discuss_reply",
                "discuss_conclude"}

REQUIRED = {
    "send_message": ["to", "body"],
    "report": ["title", "body"],
    "update_memory": ["append"],
    "sleep": [],
    "create_task": ["title", "owner"],
    "update_task": ["task_id", "status"],
    "tool": ["name"],
    "request_approval": ["kind", "title", "detail"],
    "start_discussion": ["topic", "participants"],
    "discuss_reply": ["discussion_id", "body"],
    "discuss_conclude": ["discussion_id", "conclusion"],
}

MAX_BODY = 8000
MAX_MEMORY_APPEND = 2000


class ActionInvalid(Exception):
    pass


@dataclass
class Action:
    type: str
    params: dict


def parse_action(text):
    if not text or not isinstance(text, str):
        raise ActionInvalid("respons kosong")
    data = _extract_json(text) or _extract_dsml(text)
    if data is None:
        raise ActionInvalid("tidak ada JSON aksi yang valid")
    action_type = data.get("action")
    if action_type not in ACTION_TYPES:
        raise ActionInvalid(f"tipe aksi tidak diizinkan: {action_type!r}")
    params = {k: v for k, v in data.items() if k != "action"}
    for field in ("task_id", "discussion_id", "thread_id",
                  "parent_id", "rounds"):
        if isinstance(params.get(field), str) and \
                params[field].strip().lstrip("-").isdigit():
            params[field] = int(params[field])
    for field in REQUIRED[action_type]:
        if not params.get(field):
            raise ActionInvalid(
                f"aksi {action_type} kekurangan field {field}")
    if action_type == "send_message":
        if params.get("thread_id") is None and not params.get("title"):
            raise ActionInvalid(
                "send_message thread baru wajib punya title")
        params["body"] = str(params["body"])[:MAX_BODY]
    if action_type == "report":
        params["body"] = str(params["body"])[:MAX_BODY]
    if action_type == "update_memory":
        params["append"] = str(params["append"])[:MAX_MEMORY_APPEND]
    if action_type in ("discuss_reply", "discuss_conclude"):
        if isinstance(params["discussion_id"], bool) or \
                not isinstance(params["discussion_id"], int):
            raise ActionInvalid("discussion_id harus integer")
    if action_type == "discuss_reply":
        params["body"] = str(params["body"])[:4000]
    if action_type == "discuss_conclude":
        params["conclusion"] = str(params["conclusion"])[:4000]
    if action_type == "start_discussion":
        if not isinstance(params["participants"], list) or \
                not all(isinstance(p, str)
                        for p in params["participants"]):
            raise ActionInvalid(
                "participants harus daftar nama divisi")
    return Action(type=action_type, params=params)


TOOL_NAMES = {"read_file", "list_dir", "search_text", "fetch_url",
              "write_file", "append_file", "run_command"}


def _extract_dsml(text):
    """Format tool-call bawaan DeepSeek (DSML) jadi aksi JSON setara.

    Lane DeepSeek kadang menjawab dengan blok DSML alih-alih JSON
    aksi yang diminta, dan bangun agent mati sebagai invalid_action
    di tengah task. Tiga bentuk yang terlihat di produksi:
    invoke name="tool" dengan parameter name+args, invoke bernama
    tool langsung dengan parameter argumennya, dan invoke bernama
    aksi dengan parameter field-nya.
    """
    invoke = re.search(
        r'<｜DSML｜\s*invoke\s+name="([^"]+)">(.*?)</｜DSML｜\s*invoke>',
        text, re.S)
    if not invoke:
        return None
    name, body = invoke.group(1).strip(), invoke.group(2)
    params = {}
    for pname, is_string, value in re.findall(
            r'<｜DSML｜\s*parameter\s+name="([^"]+)"'
            r'(?:\s+string="(true|false)")?>(.*?)'
            r'</｜DSML｜\s*parameter>', body, re.S):
        value = value.strip()
        if is_string == "false":
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        params[pname] = value
    if name == "tool":
        return {"action": "tool", **params}
    if name in TOOL_NAMES:
        return {"action": "tool", "name": name, "args": params}
    if name in ACTION_TYPES:
        return {"action": name, **params}
    return None


def _extract_json(text):
    candidates = []
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates.extend(fenced)
    start = text.find("{")
    if start >= 0:
        candidates.append(text[start:])
    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            data, _ = decoder.raw_decode(candidate.strip())
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "action" in data:
            return data
    return None
