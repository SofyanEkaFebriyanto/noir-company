"""Registry tool agent tier baca/tulis dengan pagar filesystem + fetch.

Semua path relatif terhadap root perusahaan dan wajib berada di dalam
root allowlist setelah realpath (symlink keluar ditolak). Nama file
yang cocok daftar tolak tidak pernah bisa dibaca/ditulis. fetch_url
anti-SSRF: IP hasil resolusi wajib publik, redirect dicek ulang.
Kegagalan dikembalikan sebagai string "Gagal: ..." untuk konteks agent.
"""
import fnmatch
import ipaddress
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

READ_TOOLS = {"read_file", "list_dir", "search_text", "fetch_url"}
WRITE_TOOLS = {"write_file", "append_file"}
MAX_READ = 32 * 1024
MAX_WRITE = 64 * 1024
MAX_FETCH = 64 * 1024


def _root(cfg):
    return os.path.realpath(cfg.get("company_root") or ".")


def _denied(cfg, real_path):
    name = os.path.basename(real_path)
    for pattern in cfg.get("deny_paths") or []:
        pat = pattern.strip("/")
        if fnmatch.fnmatch(name, pat) or \
                fnmatch.fnmatch(real_path, f"*/{pat}/*") or \
                f"/{pat}/" in real_path:
            return True
    return False


def _resolve(cfg, path, roots):
    """Realpath di dalam salah satu root, atau None bila ditolak."""
    root = _root(cfg)
    candidate = os.path.realpath(os.path.join(root, str(path or "")))
    for rel in roots:
        allowed = os.path.realpath(os.path.join(root, rel))
        if candidate == allowed or \
                candidate.startswith(allowed + os.sep):
            if _denied(cfg, candidate):
                return None
            return candidate
    return None


def _read_file(cfg, division, args):
    path = _resolve(cfg, args.get("path"),
                    cfg["tools"]["read_roots"])
    if path is None:
        return "Gagal: path di luar root baca atau terlarang."
    if not os.path.isfile(path):
        return "Gagal: file tidak ada."
    with open(path, "rb") as f:
        data = f.read(MAX_READ + 1)
    text = data[:MAX_READ].decode("utf-8", "replace")
    if len(data) > MAX_READ:
        text += "\n[...dipotong 32 KB]"
    return text


def _list_dir(cfg, division, args):
    path = _resolve(cfg, args.get("path") or "work",
                    cfg["tools"]["read_roots"])
    if path is None:
        return "Gagal: path di luar root baca atau terlarang."
    if not os.path.isdir(path):
        return "Gagal: folder tidak ada."
    entries = sorted(os.listdir(path))[:200]
    lines = []
    for name in entries:
        full = os.path.join(path, name)
        lines.append(name + ("/" if os.path.isdir(full) else ""))
    return "\n".join(lines) or "(kosong)"


def _search_text(cfg, division, args):
    query = str(args.get("query") or "")
    if not query:
        return "Gagal: query kosong."
    base = _resolve(cfg, args.get("path") or "work",
                    cfg["tools"]["read_roots"])
    if base is None:
        return "Gagal: path di luar root baca atau terlarang."
    root = _root(cfg)
    hits = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            full = os.path.join(dirpath, name)
            if _denied(cfg, os.path.realpath(full)):
                continue
            try:
                with open(full, "rb") as f:
                    text = f.read(MAX_READ).decode("utf-8", "ignore")
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if query.lower() in line.lower():
                    rel = os.path.relpath(full, root)
                    hits.append(f"{rel}:{i}: {line.strip()[:160]}")
                    if len(hits) >= 50:
                        return "\n".join(hits)
    return "\n".join(hits) or "(tidak ada hasil)"


def _host_is_public(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Tolak redirect ke host non-publik SEBELUM diikuti."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme not in ("http", "https") or \
                not parsed.hostname or \
                not _host_is_public(parsed.hostname):
            raise urllib.error.URLError(
                "redirect ke alamat non-publik ditolak")
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


def _fetch_url(cfg, division, args):
    if not cfg["tools"].get("fetch_enabled", True):
        return "Gagal: fetch_url dimatikan Bos."
    url = str(args.get("url") or "")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "Gagal: URL harus http/https publik."
    if not _host_is_public(parsed.hostname):
        return "Gagal: alamat tujuan bukan IP publik (anti-SSRF)."
    req = urllib.request.Request(
        url, headers={"User-Agent": "NoirCompany/1.0"})
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    try:
        with opener.open(req, timeout=10) as resp:
            ctype = (resp.headers.get("Content-Type") or "")
            if not any(t in ctype for t in ("text/", "json", "xml")):
                return f"Gagal: Content-Type {ctype} bukan teks."
            data = resp.read(MAX_FETCH + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return f"Gagal fetch: {e}"
    text = data[:MAX_FETCH].decode("utf-8", "replace")
    if len(data) > MAX_FETCH:
        text += "\n[...dipotong 64 KB]"
    return text


_HANDLERS = {
    "read_file": _read_file,
    "list_dir": _list_dir,
    "search_text": _search_text,
    "fetch_url": _fetch_url,
}


def run_tool(cfg, division, name, args, conn=None):
    handler = _HANDLERS.get(name)
    if handler is None:
        return (f"Gagal: tool {name!r} tidak ada di tier baca/tulis. "
                f"Yang tersedia: {', '.join(sorted(_HANDLERS))}. "
                f"Untuk langkah uang/kirim keluar/hapus/data pelanggan, "
                f"pakai request_approval.")
    try:
        return handler(cfg, division, args or {})
    except Exception as e:
        return f"Gagal: {str(e)[:200]}"
