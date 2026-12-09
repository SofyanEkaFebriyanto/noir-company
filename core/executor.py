"""Sandbox runner eksekusi perintah agent.

Tanpa shell, env bersih (kunci lane/token tidak diwariskan), rlimit
CPU/memori/ukuran file, process group sendiri supaya timeout dan
kill switch membunuh seluruh pohon proses, output dipotong.
Registry proses aktif per divisi untuk kill switch dan UI.
"""
import os
import resource
import tempfile
import signal
import subprocess
import threading
import time

MAX_OUTPUT = 8000
_registry = {}
_registry_lock = threading.Lock()


def _user_process_count():
    uid = os.getuid()
    count = 0
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if os.stat(f"/proc/{name}").st_uid == uid:
                # RLIMIT_NPROC menghitung thread, bukan hanya proses
                count += len(os.listdir(f"/proc/{name}/task"))
        except OSError:
            continue
    return count


def _limits(nproc_cap):
    def apply():
        resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
        # AS 2 GB: ruang virtual V8/Node besar, RSS tetap dibatasi
        # RAM fisik dan timeout; 512 MB membunuh Node saat start.
        resource.setrlimit(resource.RLIMIT_AS,
                           (2 * 1024 ** 3, 2 * 1024 ** 3))
        resource.setrlimit(resource.RLIMIT_FSIZE,
                           (10 * 1024 * 1024, 10 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_NPROC,
                           (nproc_cap, nproc_cap))
    return apply


def _clean_env(cwd):
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": cwd,
        "LANG": "C.UTF-8",
        "TMPDIR": cwd,
    }


def active(division=None):
    with _registry_lock:
        rows = list(_registry.values())
    if division:
        rows = [r for r in rows if r["division"] == division]
    now = time.time()
    return [{"division": r["division"], "argv": r["argv"],
             "age_s": round(now - r["started"], 1)} for r in rows]


def _kill_entry(entry):
    try:
        os.killpg(entry["pid"], signal.SIGKILL)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def kill_division(division):
    with _registry_lock:
        entries = [r for r in _registry.values()
                   if r["division"] == division]
    return sum(1 for e in entries if _kill_entry(e))


def kill_all():
    with _registry_lock:
        entries = list(_registry.values())
    return sum(1 for e in entries if _kill_entry(e))


def run(argv, cwd, timeout_s=60, division=None):
    timeout_s = max(1, min(120, int(timeout_s)))
    started = time.time()
    # Output ke file temp, bukan pipe: cap memori server dan cucu
    # setsid yang memegang pipe tidak bisa menahan communicate().
    out_file = tempfile.TemporaryFile(dir=cwd)
    err_file = tempfile.TemporaryFile(dir=cwd)
    try:
        proc = subprocess.Popen(
            [str(a) for a in argv], cwd=cwd, env=_clean_env(cwd),
            stdin=subprocess.DEVNULL, stdout=out_file,
            stderr=err_file, shell=False,
            start_new_session=True,
            preexec_fn=_limits(_user_process_count() + 64))
    except Exception:
        out_file.close()
        err_file.close()
        raise
    with _registry_lock:
        _registry[proc.pid] = {"pid": proc.pid, "division": division,
                               "argv": [str(a) for a in argv],
                               "started": started}
    timed_out = False
    try:
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    finally:
        with _registry_lock:
            _registry.pop(proc.pid, None)

    def read_capped(f, cap):
        f.seek(0)
        return f.read(cap).decode("utf-8", errors="replace")

    stdout = read_capped(out_file, MAX_OUTPUT)
    stderr = read_capped(err_file, MAX_OUTPUT - len(stdout))
    out_file.close()
    err_file.close()
    if len(stdout) + len(stderr) >= MAX_OUTPUT:
        stderr += "\n[...output dipotong]"
    return {
        "exit_code": proc.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "timed_out": timed_out,
        "duration_s": round(time.time() - started, 2),
    }
