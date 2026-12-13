"""Token scope Bos/manajer + rate limit sederhana."""
import hashlib
import hmac
import threading
import time
from collections import defaultdict, deque


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def check(cfg, header_value):
    """Kembalikan 'bos'/'manajer'/'divisi:<divisi>' atau None."""
    if not header_value or not header_value.startswith("Bearer "):
        return None
    digest = hash_token(header_value[7:].strip())
    auth_cfg = cfg.get("auth", {})
    bos = auth_cfg.get("bos_token_hash") or ""
    manager = auth_cfg.get("manager_token_hash") or ""
    if bos and hmac.compare_digest(digest, bos):
        return "bos"
    if manager and hmac.compare_digest(digest, manager):
        return "manajer"
    divisions = auth_cfg.get("division_token_hashes") or {}
    for division, expected in divisions.items():
        if expected and hmac.compare_digest(digest, expected):
            return f"divisi:{division}"
    return None


class RateLimiter:
    """Sliding window per kunci (IP+scope), per menit."""

    def __init__(self, per_minute):
        self.per_minute = per_minute
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key):
        now = time.time()
        with self._lock:
            window = self._hits[key]
            while window and window[0] < now - 60:
                window.popleft()
            if len(window) >= self.per_minute:
                return False
            window.append(now)
            return True
