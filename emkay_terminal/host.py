"""What the terminal runs on: the OVOS around it.

The terminal never knows whether it is in Emkay's worker in a browser, on
Emkay Home or on a raspOVOS. Whoever opens it gives it a Host that answers
the few questions it has; this base class answers them for any OVOS on the
machine it runs on (Linux, the bus on its usual port, the logs in
~/.local/state/mycroft), so `emkay-terminal` works on a real OVOS as it is.
Emkay's worker gives it a subclass (py/emkay_mobile/terminal.py in emkay).

Everything that is Emkay's own – the face in the welcome, its title, the
name of the skills folder – is asked of the Host too, so the rest of the
terminal doesn't know about Emkay (terminal#12).
"""
import glob
import json
import os
import platform
import sys
import threading
import time
from importlib import machinery, metadata, util

#: Entry point groups OVOS skills are found under (new and old name).
SKILL_GROUPS = ("opm.skill", "ovos.plugin.skill")
#: Where a real OVOS keeps its logs.
LOG_DIR = os.path.expanduser("~/.local/state/mycroft")


class Bus:
    """The OVOS bus, as plain dicts: send(type, data) and listen(fn) -> stop().

    fn gets every message as {"type", "data", "context"}. Made from anything
    that has emit/on/remove and sends each message as "message" (ovos-bus-client's
    MessageBusClient and ovos-utils' FakeBus both do).
    """

    def __init__(self, client, message_class):
        self.client = client
        self.Message = message_class

    def send(self, msg_type: str, data: dict = None, context: dict = None):
        self.client.emit(self.Message(msg_type, data or {}, context or {"source": "terminal"}))

    def listen(self, fn):
        def handler(raw):
            try:
                msg = json.loads(raw) if isinstance(raw, str) else json.loads(raw.serialize())
            except Exception:
                return
            if msg.get("type", "").startswith("ovos.emkay_terminal."):
                return      # this terminal's own keys and screen (serve.py): shown, they would come again
            fn({"type": msg.get("type", ""), "data": msg.get("data") or {}, "context": msg.get("context") or {}})
        self.client.on("message", handler)
        return lambda: self.client.remove("message", handler)


class Host:
    #: The name in the prompt (emkay@<name>).
    name = "ovos"
    #: Emkay's profile (full/light), or None when it isn't an Emkay.
    profile = None
    #: The welcome's title, and whether it has Emkay's face.
    title = "E M K A Y   T E R M I N A L"
    face = True
    #: The made-up folder with every installed skill's folder.
    skills_folder = "/opt/emkay/skills"

    def __init__(self, lang: str = None):
        self.lang = lang or _config_lang() or "en"
        self.started = _process_start()
        self._bus = None

    # -- what is running --------------------------------------------------------

    def version(self) -> str:
        """The assistant's version, for the welcome and `emkay status`."""
        for name in ("ovos-core", "ovos_core"):
            try:
                return f"ovos-core {metadata.version(name)}"
            except metadata.PackageNotFoundError:
                pass
        return "OpenVoiceOS"

    def status(self) -> list:
        """[(text key, value)] for `emkay status`, in order."""
        rows = [("st.version", self.version())]
        if self.profile:
            rows.append(("st.profile", self.profile))
        rows += [
            ("st.language", self.lang),
            ("st.python", sys.version.split()[0]),
            ("st.skills", str(len(self.skill_dirs()))),
        ]
        return rows

    def skill_dirs(self) -> dict:
        """{skill id: the folder its code is in}, for the skills folder."""
        out = {}
        for group in SKILL_GROUPS:
            try:
                eps = metadata.entry_points(group=group)
            except TypeError:   # Python < 3.10
                eps = metadata.entry_points().get(group, [])
            for ep in eps:
                if ep.name in out:
                    continue
                folder = _module_dir(ep.value.split(":")[0])
                if folder:
                    out[ep.name] = folder
        return dict(sorted(out.items()))

    def skill_versions(self) -> dict:
        """{skill id: its package's version}, from the entry points – which know their
        package, so nothing has to be looked for."""
        out = {}
        for group in SKILL_GROUPS:
            try:
                eps = metadata.entry_points(group=group)
            except TypeError:   # Python < 3.10
                eps = metadata.entry_points().get(group, [])
            for ep in eps:
                dist = getattr(ep, "dist", None)
                if ep.name not in out and dist is not None:
                    out[ep.name] = dist.version
        return out

    # -- the bus ------------------------------------------------------------------

    def bus(self):
        """The OVOS bus (a Bus), or None when there is none to reach."""
        if self._bus is None:
            try:
                from ovos_bus_client import MessageBusClient
                from ovos_bus_client.message import Message
                client = MessageBusClient()
                client.run_in_thread()
                client.connected_event.wait(3)
                if not client.connected_event.is_set():
                    return None
                self._bus = Bus(client, Message)
            except Exception:
                return None
        return self._bus

    def bus_client(self):
        """What a program run in the terminal gets for `MessageBusClient()` (terminal#49):
        the client under bus(). Only used where programs run in-process (Emkay)."""
        b = self.bus()
        return getattr(b, "client", None) if b is not None else None

    # -- an almost real system (terminal#52) ---------------------------------------

    def os_release(self):
        """/etc/os-release as a dict (NAME, VERSION, ID, PRETTY_NAME, HOME_URL …) where the
        terminal writes it (sysfiles.py) – None on a real machine, which has its own."""
        return None

    def pause(self):
        """While a command is busy: what was typed meanwhile, or None (Session.tick).
        Here the tty is looked at, without waiting; Emkay lets the page's messages in."""
        if not self.tty:
            return None
        import select
        fd = self.tty[0]
        try:
            if select.select([fd], [], [], 0)[0]:
                return os.read(fd, 1024).decode("utf-8", errors="replace")
        except (OSError, ValueError):
            pass
        return None

    def kernel_version(self):
        """uname -v and /proc/version's build and date ("#393 Sat Dec 12 00:42:51 UTC 2026"),
        where the machine's own isn't the one that tells (Emkay) – None: the machine's."""
        return None

    def mounts(self) -> list:
        """What is mounted: [{"source", "path", "type", "options", "kept"?, "note"?}]."""
        out = []
        try:
            with open("/proc/mounts", encoding="utf-8") as f:
                for line in f:
                    w = line.split()
                    if len(w) >= 4:
                        out.append({"source": w[0], "path": w[1].replace("\\040", " "), "type": w[2], "options": w[3]})
        except OSError:
            pass
        return out

    def unmount(self, path):
        """Take a mount away: True, False (not one that can be), or None where the terminal can't
        (a real machine: that's sudo umount)."""
        return None

    def boot_log(self):
        """The start of the machine as lines (dmesg), or None."""
        import subprocess
        try:
            p = subprocess.run(["dmesg"], capture_output=True, text=True, timeout=5)
        except Exception:   # no programs to start (Emkay), or no dmesg
            return None
        return p.stdout.splitlines() if p.returncode == 0 else None

    def log_dir(self) -> str:
        """Where the OVOS services' logs are, one <service>.log each (journalctl)."""
        return LOG_DIR

    # -- installed programs -------------------------------------------------------

    #: the machine's tty while the terminal has it raw: (fd, its settings before)
    tty = None

    def run_program(self, ctx, name, ep, args):
        """Run an installed console script as a program of its own (terminal#49).

        Its exit status – or None where there are no programs to start
        (Emkay's WebAssembly Python): then it runs in the terminal's own Python.
        """
        if sys.platform == "emscripten":
            return None
        import subprocess
        argv = [sys.executable, "-c",
                "import importlib, sys\n"
                f"f = importlib.import_module({ep.module!r})\n"
                f"for a in {(ep.attr or '').split('.')!r}:\n"
                "    f = getattr(f, a) if a else f\n"
                f"sys.argv[0] = {name!r}\n"
                "sys.exit(f())", *args]
        if self.tty and ctx.tty:
            import termios
            fd, before = self.tty
            raw = termios.tcgetattr(fd)
            termios.tcsetattr(fd, termios.TCSADRAIN, before)
            try:
                return subprocess.call(argv)
            except KeyboardInterrupt:
                return 130
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, raw)
        p = subprocess.run(argv, input=ctx.stdin or "", capture_output=True, text=True)
        if p.stdout:
            ctx.out(p.stdout)
        if p.stderr:
            ctx.err(p.stderr)
        return p.returncode

    # -- the logs -----------------------------------------------------------------

    def logs(self, lines: int = 200) -> list:
        """The last log lines of every OVOS service, oldest first."""
        out = []
        for f in sorted(glob.glob(os.path.join(LOG_DIR, "*.log"))):
            service = os.path.basename(f)[:-4]
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    out += [(service, l.rstrip("\n")) for l in fh.readlines()[-lines:]]
            except OSError:
                pass
        out.sort(key=lambda sl: sl[1][:23])
        return [f"{s}: {l}" for s, l in out[-lines:]]

    def follow_logs(self, fn):
        """Call fn(line) for each new log line until the returned stop() is called."""
        files = {f: os.path.getsize(f) for f in glob.glob(os.path.join(LOG_DIR, "*.log"))}

        def look():
            for f, at in list(files.items()):
                try:
                    size = os.path.getsize(f)
                except OSError:
                    continue
                if size < at:
                    at = 0
                if size > at:
                    with open(f, "rb") as fh:
                        fh.seek(at)
                        data = fh.read(size - at).decode("utf-8", errors="replace")
                    files[f] = size
                    service = os.path.basename(f)[:-4]
                    for line in data.splitlines():
                        fn(f"{service}: {line}")
        return self.every(1.0, look)

    # -- the machine ----------------------------------------------------------------

    def device(self) -> dict:
        """What the machine is: {"platform", "cores", "memory": {total, free}, "storage": [...]}."""
        mem = {}
        try:
            with open("/proc/meminfo") as f:
                info = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in f if l.split()[1:2]}
            mem = {"total": info.get("MemTotal", 0), "free": info.get("MemAvailable", info.get("MemFree", 0)),
                   "swap_total": info.get("SwapTotal", 0), "swap_free": info.get("SwapFree", 0)}
        except (OSError, ValueError, IndexError):
            pass
        u = platform.uname()
        return {"platform": f"{u.system} {u.release} {u.machine}", "node": u.node,
                "cores": os.cpu_count() or 1, "memory": mem, "storage": _disks(), "addresses": _addresses()}

    def processes(self) -> list:
        """[{pid, name, what, since}] for ps: the OVOS processes on this machine."""
        out = []
        for d in glob.glob("/proc/[0-9]*"):
            try:
                cmd = open(os.path.join(d, "cmdline"), "rb").read().replace(b"\0", b" ").decode().strip()
            except OSError:
                continue
            words = [w.rsplit("/", 1)[-1] for w in cmd.split()[:2]]
            if cmd and any(k in w for w in words for k in ("ovos", "mycroft", "hivemind", "emkay-")):
                out.append({"pid": int(os.path.basename(d)), "name": cmd.split()[0].rsplit("/", 1)[-1],
                            "what": cmd[:120], "since": _pid_start(d)})
        return sorted(out, key=lambda p: p["pid"])

    def services(self) -> list:
        """[{name, active, since}] for systemctl status."""
        import subprocess
        try:
            out = subprocess.run(["systemctl", "--user", "list-units", "--all", "--plain", "--no-legend", "ovos*"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        rows = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                rows.append({"name": parts[0].removesuffix(".service"), "active": parts[2] == "active", "since": None})
        return rows

    def pip(self, sub: str, packages: list, say=None, pre: bool = False) -> dict:
        """pip install/uninstall: {"ok", "error", "detail"} (Emkay's Host answers with a coroutine).
        say(line) gets pip's own lines as they come (terminal#67)."""
        import subprocess
        cmd = [sys.executable, "-m", "pip", sub] + (["-y"] if sub == "uninstall" else []) + (["--pre"] if pre and sub == "install" else []) + list(packages)
        lines = []
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                line = line.rstrip("\n")
                lines.append(line)
                if say is not None:
                    say(line)
            code = p.wait(timeout=900)
        except (OSError, subprocess.SubprocessError) as e:
            return {"ok": False, "error": str(e)}
        errors = [l for l in lines if l.startswith("ERROR")] or lines[-1:]
        return {"ok": code == 0, "error": errors[-1] if code and errors else ""}

    def restart(self) -> bool:
        """reboot: start the assistant again. False when that can't be done from here.
        In a container the one who runs it does it, asked on the bus (serve.py --restart-with)."""
        import subprocess
        ask = os.environ.get("EMKAY_TERMINAL_RESTART")
        if ask:
            bus = self.bus()
            if bus is not None:
                bus.send(ask)
            return bus is not None
        try:
            subprocess.run(["systemctl", "--user", "restart", "ovos.service"], timeout=30, check=True)
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    # -- autostart (autostart on/off) ------------------------------------------------

    def autostart(self, on: bool):
        """A small systemd user service runs ~/.emkay/autostart.sh after ovos.service.
        Returns a line to tell, or None."""
        import shutil
        import subprocess
        from . import autostart as auto
        if not shutil.which("systemctl"):
            return None
        try:
            if on:
                exe = shutil.which("emkay-terminal") or f"{sys.executable} -m emkay_terminal.cli"
                os.makedirs(os.path.dirname(auto.UNIT), exist_ok=True)
                with open(auto.UNIT, "w", encoding="utf-8") as f:
                    f.write(auto.service_text(exe))
                subprocess.run(["systemctl", "--user", "daemon-reload"], timeout=10, capture_output=True)
                subprocess.run(["systemctl", "--user", "enable", os.path.basename(auto.UNIT)], timeout=10,
                               capture_output=True, check=True)
                return f"systemd: {os.path.basename(auto.UNIT)}"
            subprocess.run(["systemctl", "--user", "disable", os.path.basename(auto.UNIT)], timeout=10,
                           capture_output=True)
            if os.path.exists(auto.UNIT):
                os.remove(auto.UNIT)
        except (OSError, subprocess.SubprocessError):
            return None
        return None

    # -- an editor around the terminal (Emkay Code) ------------------------------------
    # edit(path): open the file in the editor instead of nano – True when it did.
    # export(name, zip_bytes): put an exported skill into the editor's workspace – True when it did.
    # On a desktop there is no editor around the terminal, so neither is here.

    # -- the browser (open, issue, discuss) ------------------------------------------

    def open_url(self, url: str):
        """Open an address in this desktop's browser; None where there is none (ssh,
        a Pi without a screen) – then the terminal shows the address to click."""
        import shutil
        import subprocess
        if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
            return None
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or not shutil.which("xdg-open"):
            return None
        try:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return None

    # -- the clipboard (clip, paste) ----------------------------------------------

    def _clip_tool(self, read: bool):
        """wl-copy/xclip/xsel on this desktop – not over ssh, where OSC 52 reaches the
        clipboard of the machine you sit at."""
        import shutil
        if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
            return None
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste" if read else "wl-copy"):
            return ["wl-paste", "--no-newline"] if read else ["wl-copy"]
        if os.environ.get("DISPLAY"):
            if shutil.which("xclip"):
                return ["xclip", "-selection", "clipboard"] + (["-o"] if read else [])
            if shutil.which("xsel"):
                return ["xsel", "--clipboard", "--output" if read else "--input"]
        return None

    def clipboard_write(self, text: str):
        """True when it's on the clipboard; None: send OSC 52 instead."""
        import subprocess
        tool = self._clip_tool(read=False)
        if not tool:
            return None
        try:
            subprocess.run(tool, input=text.encode("utf-8"), timeout=5, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except (OSError, subprocess.SubprocessError):
            return None

    def clipboard_read(self):
        """The clipboard's text, or None when it can't be read here."""
        import subprocess
        tool = self._clip_tool(read=True)
        if not tool:
            return None
        try:
            return subprocess.run(tool, capture_output=True, timeout=5, check=True).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            return None

    # -- time -------------------------------------------------------------------

    def every(self, seconds: float, fn):
        """Call fn every `seconds` until the returned stop() is called (for tail -f).

        A thread here; Emkay's worker has none, so its Host uses asyncio's timer.
        """
        stopped = threading.Event()

        def loop():
            while not stopped.wait(seconds):
                fn()
        threading.Thread(target=loop, daemon=True).start()
        return stopped.set


def _module_dir(module: str):
    """The folder a module lives in, without importing it (a skill isn't loaded twice)."""
    top = module.split(".")[0]
    try:
        # sys.path afresh: a skill copied to the overlay is found in its copy, even
        # when the module was imported from where it was installed
        spec = machinery.PathFinder.find_spec(top) or util.find_spec(top)
    except (ImportError, ValueError):
        return None
    if not spec:
        return None
    if spec.submodule_search_locations:
        base = list(spec.submodule_search_locations)[0]
    elif spec.origin:
        base = os.path.dirname(spec.origin)
    else:
        return None
    rest = module.split(".")[1:]
    path = os.path.join(base, *rest)
    return path if os.path.isdir(path) else base


def _config_lang():
    try:
        from ovos_config import Configuration
        return Configuration().get("lang")
    except Exception:
        return None


def _process_start() -> float:
    """When the machine started (uptime), else this process, else now."""
    try:
        return time.time() - float(open("/proc/uptime").read().split()[0])
    except (OSError, ValueError, IndexError):
        return time.time()


def _pid_start(proc: str):
    try:
        ticks = int(open(os.path.join(proc, "stat")).read().rsplit(")", 1)[1].split()[19])
        boot = float(open("/proc/uptime").read().split()[0])
        return time.time() - boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def _addresses() -> list:
    """This machine's address on the local network (the one it would go out by)."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))          # nothing is sent; it only picks the route
            return [s.getsockname()[0]]
    except OSError:
        return []


def _disks() -> list:
    """[{name, total, used}] for the real file systems (df)."""
    import shutil
    out, seen = [], set()
    try:
        mounts = [l.split()[:3] for l in open("/proc/mounts")]
    except OSError:
        mounts = [["/", "/", ""]]
    for dev, point, kind in mounts:
        if kind in ("proc", "sysfs", "devpts", "cgroup", "cgroup2", "securityfs", "pstore", "bpf", "tracefs",
                    "debugfs", "mqueue", "hugetlbfs", "configfs", "fusectl", "autofs", "binfmt_misc", "nsfs",
                    "devtmpfs", "ramfs", "squashfs", "efivarfs", "rpc_pipefs"):
            continue
        try:
            u = shutil.disk_usage(point)
        except OSError:
            continue
        if not u.total or (dev, u.total) in seen:
            continue
        seen.add((dev, u.total))
        out.append({"name": point, "total": u.total, "used": u.used})
    return out
