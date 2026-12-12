"""An almost real system (terminal#52): /etc, /proc, uname, mount, umount, dmesg, journalctl."""
import os
import re
import time

import pytest

from emkay_terminal import Session, sysfiles
from emkay_terminal.host import Host

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class BrowserHost(Host):
    """As Emkay: no /etc or /proc of its own, mounts and a start log it knows."""
    name = "app"
    system_files = True

    def __init__(self, logs):
        super().__init__("en")
        self.started = time.time() - 90
        self._logs = logs
        self.unmounted = []
        self.timers = []

    def skill_dirs(self):
        return {}

    def version(self):
        return "Emkay 1.2 · build 7"

    def kernel_version(self):
        return "#7 Sat Dec 12 00:42:51 UTC 2026"

    def os_release(self):
        return {"NAME": "Emkay", "VERSION": "1.2 (build 7)", "ID": "emkay", "PRETTY_NAME": "Emkay 1.2"}

    def device(self):
        return {"platform": "Chrome on Linux", "cores": 2,
                "memory": {"python": {"total": 4 << 30, "used": 1 << 30}, "device": {"total": 16 << 30, "used": 0}}}

    def mounts(self):
        return [{"source": "IDBFS", "path": "/home/pyodide/.local", "type": "idbfs", "options": "rw", "note": "kept"},
                {"source": "my-skills", "path": "/mnt/my-skills", "type": "nativefs", "options": "rw"}]

    def unmount(self, path):
        if path == "/mnt/my-skills":
            self.unmounted.append(path)
            return True
        return False

    def boot_log(self):
        return ["[    0.10] Python 3.14 ready", "[    2.50] 43 skills loaded"]

    def log_dir(self):
        return self._logs

    def every(self, seconds, fn):
        self.timers.append(fn)
        return lambda: self.timers.remove(fn)


@pytest.fixture
def term(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sysfiles, "ROOT", str(tmp_path / "root"))
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "skills.log").write_text("2026-12-12 21:00:00.100 - skills - INFO - loaded hygge\n"
                                     "2026-12-12 21:00:02.000 - skills - ERROR - weather failed\n")
    (logs / "audio.log").write_text("2026-12-12 21:00:01.000 - audio - INFO - speaking\n")
    screen = []
    s = Session(screen.append, host=BrowserHost(str(logs)), lang="en", history_file=str(tmp_path / "hist"))
    s.start()
    s.root, s.logs, s.screen_log = tmp_path / "root", logs, screen

    def run(line):
        screen.clear()
        s.feed(line + "\r")
        out = ANSI.sub("", "".join(screen)).replace("\r\n", "\n")
        return out.split("\n", 1)[1] if "\n" in out else out
    s.run = run
    return s


def test_etc_and_proc_are_written_where_there_are_none(term):
    release = (term.root / "etc/os-release").read_text()
    assert "NAME=Emkay" in release and 'PRETTY_NAME="Emkay 1.2"' in release
    assert (term.root / "etc/hostname").read_text() == "app\n"
    assert "Emkay 1.2" in (term.root / "proc/version").read_text()
    assert (term.root / "proc/cpuinfo").read_text().count("processor") == 2
    mem = (term.root / "proc/meminfo").read_text()
    assert "MemTotal: 4194304 kB" in mem and "MemFree: 3145728 kB" in mem
    up = float((term.root / "proc/uptime").read_text().split()[0])
    assert 85 < up < 200
    assert "/mnt/my-skills nativefs" in (term.root / "proc/mounts").read_text()


def test_not_on_a_real_machine(tmp_path, monkeypatch):
    monkeypatch.setattr(sysfiles, "ROOT", str(tmp_path))
    host = Host("en")
    sysfiles.write_static(host)
    sysfiles.refresh(host)
    assert not os.listdir(tmp_path)


def test_uname(term):
    import platform
    assert term.run("uname -n").split()[0] == "app"
    out = term.run("uname -a")
    assert out.startswith(platform.uname().system + " app ") and platform.uname().machine in out
    assert out.splitlines()[0].split()[-1] in ("GNU/Linux", "Emkay")
    assert "#7 Sat Dec 12 00:42:51 UTC 2026" in out and term.run("uname -v").splitlines()[0] == "#7 Sat Dec 12 00:42:51 UTC 2026"
    assert "#7 Sat Dec 12" in (term.root / "proc/version").read_text()


def test_mount_lists_and_umount_takes_away(term):
    out = term.run("mount")
    assert "IDBFS on /home/pyodide/.local type idbfs (rw)" in out and "kept" in out
    assert "/mnt/my-skills" in out
    assert "no longer mounted" in term.run("umount /mnt/my-skills")
    assert term.host.unmounted == ["/mnt/my-skills"]
    assert "isn't a folder you mounted" in term.run("umount /home/pyodide/.local")


def test_dmesg(term):
    out = term.run("dmesg")
    assert "Python 3.14 ready" in out and "43 skills loaded" in out
    assert "Python" not in term.run("dmesg -n 1")


def test_journalctl(term):
    out = term.run("journalctl")
    lines = [l for l in out.splitlines() if l.startswith("[")]
    assert [l.split("]")[0] for l in lines] == ["[skills", "[audio", "[skills"]     # by time
    only = term.run("journalctl -u ovos-core")
    assert "loaded hygge" in only and "speaking" not in only and "[skills]" not in only
    assert "loaded hygge" not in term.run("journalctl -u skills -p err")
    assert "no logs" in term.run("journalctl -u ovos-gui")


def test_journalctl_follows(term):
    term.feed("journalctl -u skills -f\r")
    assert term.fg is not None and term.host.timers
    with open(term.logs / "skills.log", "a") as f:
        f.write("2026-12-12 21:00:05.000 - skills - INFO - a new line\n")
    term.screen_log.clear()
    term.host.timers[0]()
    assert "a new line" in "".join(term.screen_log)
    term.feed("\x03")
    assert term.fg is None


def test_umount_that_takes_a_moment(term):
    import asyncio

    async def unmount(path):
        await asyncio.sleep(0)
        return path == "/mnt/my-skills"

    async def main():
        term.host.unmount = unmount
        term.screen_log.clear()
        term.feed("umount /mnt/my-skills\r")
        for _ in range(50):
            await asyncio.sleep(0.01)
            if term.fg is None:
                break
        return ANSI.sub("", "".join(term.screen_log))
    assert "no longer mounted" in asyncio.run(main())
