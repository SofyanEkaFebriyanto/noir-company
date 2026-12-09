"""Antrian LLM global prioritas + klien lane OpenAI-compatible (9Router)."""
import itertools
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future
from dataclasses import dataclass

from core import audit

PRIO_BOS = 0
PRIO_APPROVAL = 1
PRIO_TASK = 2
PRIO_HEARTBEAT = 3


class LaneError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


@dataclass
class LLMResult:
    content: str
    tokens_in: int = 0
    tokens_out: int = 0
    lane: str = ""


def call_lane(lane_cfg, messages, timeout=120):
    """Satu panggilan ke lane. mock:// untuk test/dev tanpa network."""
    url = lane_cfg.get("url", "mock://")
    if url == "mock://":
        replies = lane_cfg.get("mock_replies") or []
        if replies:
            content = replies.pop(0)
        else:
            content = '{"action":"sleep","reason":"mock habis"}'
        return LLMResult(content=content, lane="mock")
    payload = json.dumps({
        "model": lane_cfg.get("model", ""),
        "messages": messages,
    }).encode()
    headers = {"Content-Type": "application/json"}
    key_env = lane_cfg.get("api_key_env") or ""
    if key_env and os.environ.get(key_env):
        headers["Authorization"] = f"Bearer {os.environ[key_env]}"
    req = urllib.request.Request(
        url.rstrip("/") + "/chat/completions", data=payload,
        headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise LaneError(f"lane HTTP {e.code}", status=e.code) from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LaneError(f"lane tidak terjangkau: {e}") from e
    return _parse_lane_body(raw, url)


def _parse_lane_body(raw, url):
    # 9Router menempelkan "data: [DONE]" setelah JSON; ambil objek pertama.
    try:
        data, _ = json.JSONDecoder().raw_decode(raw.strip())
    except json.JSONDecodeError as e:
        raise LaneError(f"respons lane bukan JSON: {raw[:200]}") from e
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise LaneError(f"respons lane tidak dikenal: {str(data)[:200]}") from e
    usage = data.get("usage") or {}
    return LLMResult(
        content=content,
        tokens_in=usage.get("prompt_tokens", 0),
        tokens_out=usage.get("completion_tokens", 0),
        lane=url)


class LLMQueue:
    """Satu worker, concurrency 1, prioritas kecil duluan.

    Retry per pengajuan maks max_attempts dengan backoff; lane cadangan
    dicoba setelah lane utama gagal. Panggilan gagal tidak memotong
    budget (pemotongan urusan pemanggil setelah sukses).
    """

    def __init__(self, lane_cfg, conn, max_attempts=3, backoff=(2, 8, 30)):
        self.lane_cfg = lane_cfg
        self.conn = conn
        self.max_attempts = max_attempts
        self.backoff = list(backoff)
        self._queue = queue.PriorityQueue()
        self._counter = itertools.count()
        self._thread = None
        self._stopped = threading.Event()

    def submit(self, priority, agent_id, messages):
        future = Future()
        self._queue.put((priority, next(self._counter),
                         agent_id, messages, future))
        return future

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stopped.clear()
        self._thread = threading.Thread(
            target=self._worker, name="llm-queue", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopped.set()
        self._queue.put((99, next(self._counter), None, None, None))
        if self._thread:
            self._thread.join(timeout=5)

    def pending(self):
        return self._queue.qsize()

    def _worker(self):
        while not self._stopped.is_set():
            item = self._queue.get()
            _, _, agent_id, messages, future = item
            if agent_id is None:
                break
            if future.cancelled():
                audit.log(self.conn, agent_id, "llm_skipped",
                          {"reason": "dibatalkan penunggu"})
                continue
            self._run(agent_id, messages, future)

    def _run(self, agent_id, messages, future):
        urls = [self.lane_cfg.get("url", "mock://")] + \
            list(self.lane_cfg.get("fallback_urls") or [])
        last_error = None
        for attempt in range(self.max_attempts):
            for url in urls:
                cfg = dict(self.lane_cfg, url=url)
                started = time.time()
                try:
                    result = call_lane(cfg, messages)
                except LaneError as e:
                    last_error = e
                    audit.log(self.conn, agent_id, "llm_error",
                              {"lane": url, "status": e.status,
                               "attempt": attempt + 1,
                               "error": str(e)[:200]})
                    continue
                audit.log(self.conn, agent_id, "llm_call",
                          {"lane": result.lane,
                           "tokens_in": result.tokens_in,
                           "tokens_out": result.tokens_out,
                           "duration_s": round(time.time() - started, 2)})
                future.set_result(result)
                return
            if attempt < self.max_attempts - 1 and self.backoff:
                delay = self.backoff[min(attempt, len(self.backoff) - 1)]
                if delay:
                    time.sleep(delay)
        future.set_exception(last_error or LaneError("lane gagal"))
