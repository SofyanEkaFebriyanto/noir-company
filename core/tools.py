"""Registry tool agent tier baca/tulis dengan pagar filesystem + fetch.

Semua path relatif terhadap root perusahaan dan wajib berada di dalam
root allowlist setelah realpath (symlink keluar ditolak). Nama file
yang cocok daftar tolak tidak pernah bisa dibaca/ditulis. fetch_url
anti-SSRF: IP hasil resolusi wajib publik, redirect dicek ulang.
Kegagalan dikembalikan sebagai string "Gagal: ..." untuk konteks agent.
"""
import fnmatch
import http.client
from core import executor
import ssl
import json
import time
import ipaddress
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

READ_TOOLS = {"read_file", "list_dir", "search_text", "fetch_url"}
WRITE_TOOLS = {"write_file", "append_file"}
EXEC_TOOLS = {"run_command"}
MAX_READ = 32 * 1024
MAX_WRITE = 64 * 1024
MAX_FETCH = 64 * 1024


def _root(cfg):
    return os.path.realpath(cfg.get("company_root") or ".")


def _denied(cfg, real_path):
    name = os.path.basename(real_path)
    for pattern in cfg.get("deny_paths") or []:
        pat = pattern.strip("/").replace("~/", "")
        if fnmatch.fnmatch(name, pat) or \
                fnmatch.fnmatch(real_path, f"*/{pat}/*") or \
                f"/{pat}/" in real_path:
            return True
    return False


def _resolve(cfg, path, roots):
    """Realpath di dalam salah satu root, atau None bila ditolak."""
    root = _root(cfg)
    raw = str(path or "")
    candidate = os.path.realpath(
        raw if os.path.isabs(raw) else os.path.join(root, raw))
    for rel in roots:
        allowed = os.path.realpath(
            rel if os.path.isabs(rel) else os.path.join(root, rel))
        if candidate == allowed or \
                candidate.startswith(allowed + os.sep):
            if _denied(cfg, candidate):
                return None
            return candidate
    return None


def _read_roots(cfg):
    return list(cfg["tools"]["read_roots"]) + \
        list(cfg.get("project_roots") or [])


def _read_file(cfg, division, args):
    path = _resolve(cfg, args.get("path"), _read_roots(cfg))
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
    path = _resolve(cfg, args.get("path") or "work", _read_roots(cfg))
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
    base = _resolve(cfg, args.get("path") or "work", _read_roots(cfg))
    if base is None:
        return "Gagal: path di luar root baca atau terlarang."
    root = _root(cfg)
    hits = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            full = os.path.join(dirpath, name)
            real = os.path.realpath(full)
            if real != base and not real.startswith(base + os.sep):
                continue
            if _denied(cfg, real):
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


def _resolve_public_ip(host, port):
    """Resolusi sekali; kembalikan IP publik pertama atau None.

    Semua IP hasil resolusi wajib publik. Koneksi kemudian dipin ke
    IP ini, jadi DNS rebinding antara cek dan konek tidak bisa
    mengalihkan fetch ke alamat internal.
    """
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError:
        return None
    if not infos:
        return None
    chosen = None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return None
        if chosen is None:
            chosen = info[4][0]
    return chosen


def _host_is_public(host):
    return _resolve_public_ip(host, None) is not None


def _fetch_once(url):
    """Satu request ke IP terpin. Return (status, headers, body)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL harus http/https publik")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    ip = _resolve_public_ip(parsed.hostname, port)
    if ip is None:
        raise ValueError("alamat tujuan bukan IP publik (anti-SSRF)")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    host_header = parsed.hostname
    if parsed.port:
        host_header += f":{parsed.port}"
    headers = {"Host": host_header, "User-Agent": "NoirCompany/1.0",
               "Accept": "text/html,application/json,text/plain,*/*"}
    if parsed.scheme == "https":
        context = ssl.create_default_context()
        raw = socket.create_connection((ip, port), timeout=10)
        sock = context.wrap_socket(raw, server_hostname=parsed.hostname)
        conn = http.client.HTTPSConnection(ip, port, timeout=10)
        conn.sock = sock
    else:
        conn = http.client.HTTPConnection(ip, port, timeout=10)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        body = resp.read(MAX_FETCH + 1)
        return resp.status, dict(resp.getheaders()), body
    finally:
        conn.close()


def _fetch_url(cfg, division, args):
    if not cfg["tools"].get("fetch_enabled", True):
        return "Gagal: fetch_url dimatikan Bos."
    url = str(args.get("url") or "")
    for _ in range(4):
        try:
            status, headers, data = _fetch_once(url)
        except ValueError as e:
            return f"Gagal: {e}."
        except (OSError, http.client.HTTPException) as e:
            return f"Gagal fetch: {e}"
        if status in (301, 302, 303, 307, 308):
            location = headers.get("Location") or headers.get("location")
            if not location:
                return f"Gagal: redirect {status} tanpa Location."
            url = urllib.parse.urljoin(url, location)
            continue
        if status != 200:
            return f"Gagal: HTTP {status} dari tujuan."
        ctype = headers.get("Content-Type") or \
            headers.get("content-type") or ""
        if not any(t in ctype for t in ("text/", "json", "xml")):
            return f"Gagal: Content-Type {ctype} bukan teks."
        text = data[:MAX_FETCH].decode("utf-8", "replace")
        if "text/html" in ctype:
            # HTML mentah memenuhi konteks agent dan mendorongnya
            # menulis script fetch sendiri. Kembalikan teks bacanya.
            import html as html_mod
            import re as re_mod
            text = re_mod.sub(
                r"(?is)<(script|style|noscript)[^>]*>.*?</\1>",
                " ", text)
            text = re_mod.sub(r"(?s)<[^>]+>", " ", text)
            text = html_mod.unescape(text)
            text = re_mod.sub(r"[ \t]+", " ", text)
            text = re_mod.sub(r"\n\s*\n+", "\n\n", text).strip()
        if len(text) > 12000:
            text = text[:12000] + "\n[...dipotong 12 ribu karakter]"
        return text
    return "Gagal: redirect terlalu banyak."


_GIT_OK = {"status", "diff", "log", "show"}
_FILE_CMDS = {"ls", "cat", "head", "tail", "wc", "grep", "find"}
_WRITE_FLAGS = {"-o", "--output", "-i", "-delete", "-exec",
                "-execdir", "--in-place", "-fprintf", "-fprint",
                "-fls", "-ok", "-okdir", "-r", "-R",
                "--recursive"}
_GIT_FLAGS_OK = {"--oneline", "--stat", "--name-only", "--short",
                 "-s", "--porcelain"}


def _exec_cwd(cfg, division, cwd_arg):
    root = _root(cfg)
    rel = cwd_arg or f"work/{division}"
    candidate = os.path.realpath(os.path.join(root, str(rel)))
    allowed = [os.path.realpath(os.path.join(root, "work", division)),
               os.path.realpath(os.path.join(root, "work", "shared"))]
    allowed += [os.path.realpath(p)
                for p in cfg.get("project_roots") or []]
    for base in allowed:
        if candidate == base or candidate.startswith(base + os.sep):
            return candidate
    return None


def _script_resolve(cfg, division, path, cwd=None):
    """Path absolut script yang ada dan sah, atau None.

    Kandidat relatif root perusahaan dan relatif cwd; yang dipakai
    persis kandidat yang lolos, bukan tafsir lain saat eksekusi.
    """
    root = _root(cfg)
    raw = str(path)
    candidates = []
    if os.path.isabs(raw):
        candidates.append(os.path.realpath(raw))
    else:
        candidates.append(os.path.realpath(os.path.join(root, raw)))
        if cwd:
            candidates.append(os.path.realpath(os.path.join(cwd, raw)))
    allowed = [os.path.realpath(os.path.join(root, "work", division)),
               os.path.realpath(os.path.join(root, "work", "shared"))]
    allowed += [os.path.realpath(p)
                for p in cfg.get("project_roots") or []]
    for candidate in candidates:
        if os.path.isfile(candidate) and not _denied(cfg, candidate) \
                and any(candidate.startswith(base + os.sep)
                        for base in allowed):
            return candidate
    return None


def _validate_argv(cfg, division, argv, cwd=None):
    """None bila sah, string alasan penolakan bila tidak."""
    if not argv or not all(isinstance(a, str) for a in argv):
        return "argv harus daftar string tidak kosong."
    program = os.path.basename(argv[0])
    allowlist = (cfg.get("exec") or {}).get("allowlist") or []
    if program not in allowlist:
        return (f"perintah {program!r} di luar allowlist Bos. Bila "
                f"memang perlu, minta request_approval dengan kind "
                f"sesuai dampaknya dan field command berisi argv "
                f"persis ini, lalu jalankan ulang dengan approval_id "
                f"setelah disetujui.")
    args = argv[1:]
    if program in ("python3", "node"):
        if not args:
            return f"{program} wajib menyebut path script."
        if args[0] in ("-c", "-e", "--eval"):
            return f"{program} {args[0]} ditolak: tulis script ke " \
                   f"folder divisimu dulu."
        if program == "python3" and args[:2] == ["-m", "unittest"]:
            return None
        if args[0].startswith("-"):
            return f"flag {args[0]} tidak diizinkan untuk {program}."
        resolved = _script_resolve(cfg, division, args[0], cwd=cwd)
        if resolved is None:
            return ("script harus ada dan berada di folder divisimu "
                    "sendiri, work/shared/, atau folder proyek "
                    "terdaftar.")
        argv[1] = resolved
        return None
    if program == "git":
        if not args or args[0] not in _GIT_OK:
            return ("git hanya boleh subcommand baca: "
                    + ", ".join(sorted(_GIT_OK)) + ".")
        for arg in args[1:]:
            if arg.startswith("-") and arg not in _GIT_FLAGS_OK and \
                    not (arg.startswith("-n") and arg[2:].isdigit()):
                return f"flag git {arg} tidak diizinkan."
            if not arg.startswith("-"):
                resolved = _arg_path(cfg, arg, cwd)
                if resolved is None:
                    return (f"path {arg!r} di luar root baca atau "
                            f"terlarang.")
        return None
    if program in _FILE_CMDS:
        pattern_seen = program != "grep"
        for i, arg in enumerate(args):
            if arg in _WRITE_FLAGS or any(
                    arg.startswith(f + "=") for f in _WRITE_FLAGS) or \
                    arg.startswith("--output"):
                return f"flag {arg} bisa menulis atau rekursif " \
                       f"tanpa saringan, ditolak."
            if arg.startswith("-") and arg != "-":
                continue
            if not pattern_seen:
                pattern_seen = True
                continue  # pola grep, bukan path
            resolved = _arg_path(cfg, arg, cwd)
            if resolved is None:
                return (f"path {arg!r} di luar root baca atau "
                        f"terlarang.")
            argv[i + 1] = resolved
        return None
    return f"perintah {program!r} belum punya aturan validasi."


def _arg_path(cfg, arg, cwd):
    """Path absolut argumen file yang sah, atau None.

    Ditafsirkan relatif root perusahaan lalu relatif cwd; kandidat
    yang lolos daftar tolak + read roots yang dipakai persis.
    Argumen yang tidak ada sebagai file tetap harus lolos pagar
    leksikal salah satu tafsir.
    """
    root = _root(cfg)
    raw = str(arg)
    if os.path.isabs(raw):
        candidates = [os.path.realpath(raw)]
    else:
        candidates = [os.path.realpath(os.path.join(root, raw))]
        if cwd:
            candidates.append(os.path.realpath(os.path.join(cwd, raw)))
    roots = []
    for rel in _read_roots(cfg):
        roots.append(os.path.realpath(
            rel if os.path.isabs(rel) else os.path.join(root, rel)))
    for candidate in candidates:
        if not _denied(cfg, candidate) and any(
                candidate == base or
                candidate.startswith(base + os.sep) for base in roots):
            return candidate
    return None


def _cwd_fingerprint_value(cfg, cwd):
    root = _root(cfg)
    if cwd == root or cwd.startswith(root + os.sep):
        return os.path.relpath(cwd, root)
    return cwd  # folder proyek: bentuk absolut yang agent ajukan


def _run_command(cfg, division, args, conn=None):
    exec_cfg = cfg.get("exec") or {}
    if not exec_cfg.get("enabled"):
        return "Gagal: eksekusi dimatikan Bos."
    if conn is not None:
        row = conn.execute(
            "SELECT status FROM agents WHERE division=?",
            (division,)).fetchone()
        kill = conn.execute(
            "SELECT value FROM kv WHERE key='kill_switch'").fetchone()
        if (row and row["status"] == "killed") or \
                (kill and kill["value"] == "on"):
            return "Gagal: kill switch aktif, eksekusi dibatalkan."
    argv = list(args.get("argv") or [])
    cwd = _exec_cwd(cfg, division, args.get("cwd"))
    if cwd is None:
        return ("Gagal: cwd harus di folder divisimu, work/shared/, "
                "atau folder proyek terdaftar.")
    os.makedirs(cwd, exist_ok=True)
    approval_id = args.get("approval_id")
    if approval_id is not None:
        # argv jalan persis seperti yang Bos lihat, relatif cwd;
        # daftar tolak tetap berlaku sebelum approval dikonsumsi.
        for arg in argv[1:]:
            if isinstance(arg, str) and _denied(
                    cfg, os.path.realpath(os.path.join(cwd, arg))):
                return ("Gagal: argumen menunjuk file terlarang, "
                        "approval tidak dikonsumsi.")
        import shutil
        if not argv or shutil.which(
                str(argv[0]),
                path="/usr/local/bin:/usr/bin:/bin") is None:
            return ("Gagal: binary perintah tidak ditemukan, "
                    "approval tidak dikonsumsi.")
        from core import approvals
        fingerprint = approvals.command_fingerprint(
            argv, _cwd_fingerprint_value(cfg, cwd))
        try:
            approvals.consume(conn, approval_id, division, fingerprint)
        except Exception as e:
            return f"Gagal: approval perintah {e}"
    else:
        problem = _validate_argv(cfg, division, argv, cwd=cwd)
        if problem:
            return f"Gagal: {problem}"
    try:
        result = executor.run(argv, cwd=cwd,
                              timeout_s=exec_cfg.get("timeout_s", 60),
                              division=division)
    except (FileNotFoundError, PermissionError, OSError) as e:
        return f"Gagal menjalankan perintah: {e}"
    label = "timeout, proses dibunuh" if result["timed_out"] else \
        f"exit {result['exit_code']}"
    body = (result["stdout"] + result["stderr"]).strip()
    return f"Perintah selesai ({label}, {result['duration_s']}d):\n{body}"


def _write_target(cfg, division, path):
    """Path tulis sah: subfolder divisi sendiri/shared/folder proyek."""
    root = _root(cfg)
    raw = str(path or "")
    candidate = os.path.realpath(
        raw if os.path.isabs(raw) else os.path.join(root, raw))
    for project in cfg.get("project_roots") or []:
        allowed = os.path.realpath(project)
        if candidate.startswith(allowed + os.sep) and \
                not _denied(cfg, candidate):
            return candidate, allowed
    for rel in cfg["tools"]["write_roots"]:
        allowed = os.path.realpath(os.path.join(root, rel))
        if candidate.startswith(allowed + os.sep):
            inner = os.path.relpath(candidate, allowed)
            first = inner.split(os.sep)[0]
            if first not in (division, "shared"):
                return None
            if _denied(cfg, candidate):
                return None
            return candidate, os.path.dirname(candidate)
    return None


def _acquire_lock(conn, folder, division):
    if conn is None:
        return True
    key = f"write_lock:{folder}"
    now = time.time()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT value FROM kv WHERE key=?",
                           (key,)).fetchone()
        if row:
            try:
                lock = json.loads(row["value"])
            except (ValueError, TypeError):
                lock = {}
            if lock.get("division") not in (None, division) and \
                    lock.get("expires", 0) > now:
                conn.rollback()
                return False
        conn.execute(
            "INSERT INTO kv(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps({"division": division,
                              "expires": now + 600})))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def _write(cfg, division, args, conn, append):
    target = _write_target(cfg, division, args.get("path"))
    if target is None:
        return ("Gagal: path tulis harus di folder divisimu sendiri "
                f"(work/{division}/) atau work/shared/, dan tidak "
                "terlarang.")
    path, lock_root = target
    content = str(args.get("content") or "")
    if len(content.encode()) > MAX_WRITE:
        return "Gagal: content melebihi 64 KB."
    if append and os.path.isfile(path) and \
            os.path.getsize(path) + len(content.encode()) > 1024 * 1024:
        return "Gagal: file sudah mencapai batas 1 MB."
    folder = os.path.dirname(path)
    if not _acquire_lock(conn, lock_root, division):
        return ("Gagal: folder sedang dikunci agent lain, "
                "coba lagi nanti.")
    os.makedirs(folder, exist_ok=True)
    with open(path, "a" if append else "w", encoding="utf-8") as f:
        f.write(content)
    rel = os.path.relpath(path, _root(cfg))
    return f"{'Ditambahkan ke' if append else 'Ditulis'} {rel} " \
           f"({len(content.encode())} byte)."


def _write_file(cfg, division, args, conn=None):
    return _write(cfg, division, args, conn, append=False)


def _append_file(cfg, division, args, conn=None):
    return _write(cfg, division, args, conn, append=True)


_HANDLERS = {
    "read_file": _read_file,
    "list_dir": _list_dir,
    "search_text": _search_text,
    "fetch_url": _fetch_url,
    "write_file": _write_file,
    "append_file": _append_file,
    "run_command": _run_command,
}


def run_tool(cfg, division, name, args, conn=None):
    handler = _HANDLERS.get(name)
    if handler is None:
        return (f"Gagal: tool {name!r} tidak ada di tier baca/tulis. "
                f"Yang tersedia: {', '.join(sorted(_HANDLERS))}. "
                f"Untuk langkah uang/kirim keluar/hapus/data pelanggan, "
                f"pakai request_approval.")
    try:
        if name in WRITE_TOOLS or name in EXEC_TOOLS:
            return handler(cfg, division, args or {}, conn=conn)
        return handler(cfg, division, args or {})
    except Exception as e:
        return f"Gagal: {str(e)[:200]}"
