"""Sandbox runner eksekusi perintah agent.

Tanpa shell, env bersih (kunci lane/token tidak diwariskan), rlimit
CPU/memori/ukuran file, process group sendiri supaya timeout dan
kill switch membunuh seluruh pohon proses, output dipotong.
Registry proses aktif per divisi untuk kill switch dan UI.
"""
import os
import resource
import signal
import subprocess
import threading
import time

MAX_OUTPUT = 8000
_registry = {}
_registry_lock = threading.Lock()


def _limits():
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    resource.setrlimit(resource.RLIMIT_AS,
                       (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE,
                       (10 * 1024 * 1024, 10 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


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
    proc = subprocess.Popen(
        [str(a) for a in argv], cwd=cwd, env=_clean_env(cwd),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, shell=False,
        start_new_session=True, preexec_fn=_limits)
    with _registry_lock:
        _registry[proc.pid] = {"pid": proc.pid, "division": division,
                               "argv": [str(a) for a in argv],
                               "started": started}
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass
        stdout, stderr = proc.communicate()
    finally:
        with _registry_lock:
            _registry.pop(proc.pid, None)
    combined = (stdout or "") + (stderr or "")
    if len(combined) > MAX_OUTPUT:
        keep = MAX_OUTPUT // 2
        stdout = (stdout or "")[:keep]
        stderr = (stderr or "")[:MAX_OUTPUT - len(stdout)]
        stderr += "\n[...output dipotong]"
    return {
        "exit_code": proc.returncode,
        "stdout": stdout or "",
        "stderr": stderr or "",
        "timed_out": timed_out,
        "duration_s": round(time.time() - started, 2),
    }
