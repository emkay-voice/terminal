"""An almost real system (terminal#52): /etc and /proc as a Linux machine has them.

On a real machine they are there already, and nothing here touches them.
Where they aren't – Emkay: one WebAssembly Python, its root in memory – the
terminal writes them from what the Host knows, and brings the changing ones
up to date before each command. So `cat /proc/meminfo`, `grep NAME
/etc/os-release` and Python's own open() see what free, uptime and uname say.
"""
import io
import os
import platform
import sys
import time

#: where the files go (tests point it elsewhere)
ROOT = "/"


def here(host) -> bool:
    """Should the terminal write them? Only where the machine has none of its own."""
    return bool(getattr(host, "system_files", sys.platform == "emscripten"))


def _path(rel):
    return os.path.join(ROOT, rel.lstrip("/"))


def _write(rel, text):
    path = _path(rel)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass


def hostname(host) -> str:
    return getattr(host, "name", "") or platform.node() or "localhost"


def _quote(v):
    v = str(v)
    return v if v.replace("_", "").replace("-", "").replace(".", "").isalnum() else '"' + v.replace('"', '\\"') + '"'


def write_static(host):
    """What doesn't change while it runs: /etc/os-release, /etc/hostname, /proc/version, /proc/cpuinfo."""
    if not here(host):
        return
    release = host.os_release() if hasattr(host, "os_release") else None
    if release:
        text = "".join(f"{k}={_quote(v)}\n" for k, v in release.items())
        _write("etc/os-release", text)
        _write("usr/lib/os-release", text)
    _write("etc/hostname", hostname(host) + "\n")
    u = platform.uname()
    version = (host.kernel_version() if hasattr(host, "kernel_version") else None) or u.version
    _write("proc/version", f"{u.system} version {u.release} ({host.version()}) {version}\n")
    cores = (host.device().get("cores") if hasattr(host, "device") else None) or os.cpu_count() or 1
    _write("proc/cpuinfo", "".join(
        f"processor\t: {n}\nmodel name\t: {u.machine} ({u.system})\ncpu cores\t: {cores}\n\n" for n in range(int(cores))))


def _kb(n):
    return f"{int((n or 0) // 1024):>8} kB"


def refresh(host):
    """What changes: /proc/uptime, /proc/meminfo, /proc/loadavg, /proc/mounts."""
    if not here(host):
        return
    up = max(0.0, time.time() - getattr(host, "started", time.time()))
    _write("proc/uptime", f"{up:.2f} {up:.2f}\n")
    _write("proc/loadavg", "0.00 0.00 0.00 1/1 1\n")
    try:
        mem = host.device().get("memory") or {}
    except Exception:
        mem = {}
    parts = [v for v in mem.values() if isinstance(v, dict) and v.get("total")]
    if parts:   # the first is the assistant's own (Emkay: its Python), not the whole device
        total, used = parts[0]["total"], parts[0].get("used") or 0
    else:
        total, used = mem.get("total") or 0, (mem.get("total") or 0) - (mem.get("free") or 0)
    if total:
        free = max(0, total - used)
        _write("proc/meminfo", f"MemTotal:{_kb(total)}\nMemFree:{_kb(free)}\nMemAvailable:{_kb(free)}\n"
                               f"SwapTotal:{_kb(0)}\nSwapFree:{_kb(0)}\n")
    try:
        mounts = host.mounts() if hasattr(host, "mounts") else []
    except Exception:
        mounts = []
    if mounts:
        _write("proc/mounts", "".join(
            f"{m.get('source', 'none')} {m['path']} {m.get('type', '?')} {m.get('options', 'rw')} 0 0\n" for m in mounts))
