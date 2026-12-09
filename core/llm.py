"""Antrian LLM per lane prioritas + klien lane OpenAI-compatible.

Tiap divisi boleh punya provider sendiri (config `lanes`); antrian
terpisah per lane (kunci url+model) supaya 429/lambat satu provider
tidak menyumbat divisi lain. Prioritas berlaku di dalam satu lane.
"""
import itertools
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future, InvalidStateError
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
        if lane_cfg.get("mock_delay"):
            time.sleep(lane_cfg["mock_delay"])
        if lane_cfg.get("mock_fail"):
            raise LaneError("mock lane gagal", status=429)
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


def lane_for(cfg, division):
    """Lane divisi dari config `lanes`, jatuh ke lane global `lane`."""
    lanes = cfg.get("lanes") or {}
    return lanes.get(division) or cfg.get("lane") or {"url": "mock://"}


def _lane_key(lane_cfg):
    return (lane_cfg.get("url", "mock://"), lane_cfg.get("model", ""),
            lane_cfg.get("api_key_env", ""))


class LLMQueue:
    """Router antrian per lane: satu worker per kunci (url, model).

    Retry per pengajuan maks max_attempts dengan backoff; lane cadangan
    (fallback_urls di lane divisi) dicoba setelah lane utama gagal.
    Worker dibuat malas saat submit pertama ke lane itu.
    """

    def __init__(self, cfg, conn, max_attempts=3, backoff=(2, 8, 30)):
        self.cfg = cfg
        self.conn = conn
        self.max_attempts = max_attempts
        self.backoff = list(backoff)
        self._lanes = {}  # key -> PriorityQueue
        self._threads = {}
        self._counter = itertools.count()
        self._lock = threading.Lock()
        self._started = False
        self._stopped = threading.Event()

    def submit(self, priority, agent_id, messages, lane_cfg):
        future = Future()
        if self._stopped.is_set():
            future.set_exception(LaneError("antrian LLM berhenti"))
            return future
        key = _lane_key(lane_cfg)
        with self._lock:
            q = self._lanes.get(key)
            if q is None:
                q = queue.PriorityQueue()
                self._lanes[key] = q
                if self._started and not self._stopped.is_set():
                    self._spawn(key, q)
        q.put((priority, next(self._counter),
               agent_id, messages, lane_cfg, future))
        return future

    def _spawn(self, key, q):
        t = threading.Thread(target=self._worker, args=(q,),
                             name=f"llm-{key[1] or key[0]}", daemon=True)
        self._threads[key] = t
        t.start()

    def start(self):
        with self._lock:
            self._started = True
            self._stopped.clear()
            for key, q in self._lanes.items():
                thread = self._threads.get(key)
                if thread is None or not thread.is_alive():
                    self._spawn(key, q)

    def stop(self):
        self._stopped.set()
        with self._lock:
            queues = list(self._lanes.values())
            threads = list(self._threads.values())
        for q in queues:
            q.put((99, next(self._counter), None, None, None, None))
        for t in threads:
            t.join(timeout=5)

    def pending(self):
        with self._lock:
            return sum(q.qsize() for q in self._lanes.values())

    def _worker(self, q):
        while not self._stopped.is_set():
            _, _, agent_id, messages, lane_cfg, future = q.get()
            if agent_id is None:
                break
            if future.cancelled():
                audit.log(self.conn, agent_id, "llm_skipped",
                          {"reason": "dibatalkan penunggu"})
                continue
            try:
                self._run(agent_id, messages, lane_cfg, future)
            except Exception as e:
                audit.log(self.conn, agent_id, "llm_worker_error",
                          {"error": str(e)[:200]})

    def _run(self, agent_id, messages, lane_cfg, future):
        urls = [lane_cfg.get("url", "mock://")] + \
            list(lane_cfg.get("fallback_urls") or [])
        last_error = None
        for attempt in range(self.max_attempts):
            for url in urls:
                cfg = dict(lane_cfg, url=url)
                started = time.time()
                try:
                    result = call_lane(cfg, messages)
                except LaneError as e:
                    last_error = e
                    audit.log(self.conn, agent_id, "llm_error",
                              {"lane": url, "model": lane_cfg.get("model"),
                               "status": e.status,
                               "attempt": attempt + 1,
                               "error": str(e)[:200]})
                    continue
                audit.log(self.conn, agent_id, "llm_call",
                          {"lane": result.lane,
                           "model": lane_cfg.get("model"),
                           "tokens_in": result.tokens_in,
                           "tokens_out": result.tokens_out,
                           "duration_s": round(time.time() - started, 2)})
                try:
                    future.set_result(result)
                except InvalidStateError:
                    audit.log(self.conn, agent_id, "llm_late_result",
                              {"reason": "penunggu sudah menyerah, "
                                         "hasil dibuang"})
                return
            if attempt < self.max_attempts - 1 and self.backoff:
                delay = self.backoff[min(attempt, len(self.backoff) - 1)]
                if delay:
                    time.sleep(delay)
        try:
            future.set_exception(last_error or LaneError("lane gagal"))
        except InvalidStateError:
            pass
