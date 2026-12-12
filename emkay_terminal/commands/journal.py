"""dmesg and journalctl (terminal#52): the logs where fingers that know Linux look.

dmesg is the machine's start: in Emkay, the worker booting – Python, the
bundle, the skills loading, and how long each took (Host.boot_log()). -w
keeps following the log after it.

journalctl reads OVOS' service logs, one <service>.log each in the folder a
real OVOS keeps them in (Host.log_dir(): ~/.local/state/mycroft; Emkay writes
its own there too). -u picks one service, by its name or its systemd unit
(ovos-core, ovos-audio …); -f follows, -n says how many lines, -p a level.
"""
import os

from .. import style
from . import Stream, UsageError, command, options

#: systemd unit -> the log it writes
UNITS = {"ovos-core": "skills", "ovos-skills": "skills", "ovos-messagebus": "bus", "ovos-bus": "bus",
         "ovos-audio": "audio", "ovos-listener": "voice", "ovos-dinkum-listener": "voice", "ovos-voice": "voice",
         "ovos-gui": "gui", "ovos-gui-messagebus": "gui", "ovos-phal": "phal", "ovos-phal-admin": "phal",
         "ovos-media": "media", "ovos-enclosure": "enclosure"}
#: journalctl -p: its words and numbers, to the level in an OVOS line
LEVELS = {"0": "CRITICAL", "1": "CRITICAL", "2": "CRITICAL", "3": "ERROR", "4": "WARNING", "5": "INFO",
          "6": "INFO", "7": "DEBUG", "emerg": "CRITICAL", "alert": "CRITICAL", "crit": "CRITICAL",
          "err": "ERROR", "error": "ERROR", "warning": "WARNING", "warn": "WARNING", "notice": "INFO",
          "info": "INFO", "debug": "DEBUG"}
ORDER = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def _colour(ctx, line):
    if not ctx.tty:
        return line
    for word, c in (("ERROR", style.BAD), ("CRITICAL", style.BAD), ("WARNING", style.WARN)):
        if f" {word} " in line or f"- {word} -" in line:
            return f"{c}{line}{style.OFF}"
    return line


class _Follow(Stream):
    """New lines in files, as tail -f: looked at every half second."""

    def __init__(self, ctx, files, show):
        self.ctx, self.files, self.show = ctx, files, show
        self.at = {f: (os.path.getsize(f) if os.path.exists(f) else 0) for f in files}
        self._stop = None

    def start(self, emit):
        def tick():
            for f in self.files:
                try:
                    size = os.path.getsize(f)
                except OSError:
                    continue
                at = self.at.get(f, 0)
                if size < at:          # cut shorter (rotated): from its start
                    at = 0
                if size > at:
                    with open(f, encoding="utf-8", errors="replace") as fh:
                        fh.seek(at)
                        text = fh.read()
                    self.at[f] = size
                    for line in text.splitlines():
                        shown = self.show(f, line)
                        if shown is not None:
                            emit(shown + "\n")
        self._stop = self.ctx.host.every(0.5, tick)

    def stop(self):
        if self._stop:
            self._stop()


def _service(name):
    name = name[:-8] if name.endswith(".service") else name
    return UNITS.get(name, name[5:] if name.startswith("ovos-") else name)


@command("journalctl", group="ovos", usage="journalctl [-u service] [-f] [-n lines] [-p level]")
def journalctl(ctx, args):
    opts, rest = options(args, flags="fe", values="unp", long={"unit": "u", "follow": "f", "lines": "n", "priority": "p"})
    if rest:
        raise UsageError(rest[0])
    folder = ctx.host.log_dir()
    try:
        names = sorted(n[:-4] for n in os.listdir(folder) if n.endswith(".log"))
    except OSError:
        names = []
    if opts.get("u"):
        want = _service(opts["u"])
        names = [n for n in names if n == want]
    if not names:
        ctx.err(ctx.t("journal.none", folder=ctx.fs.show(folder)))
        return 1
    level = LEVELS.get(str(opts.get("p", "")).lower()) if opts.get("p") else None
    if opts.get("p") and not level:
        raise UsageError("-p " + opts["p"])
    allowed = set(ORDER[ORDER.index(level):]) if level else None
    many = len(names) > 1

    def show(path, line):
        if allowed is not None and not any(f" {w} " in line or f"- {w} -" in line for w in allowed):
            return None
        name = os.path.basename(path)[:-4]
        return _colour(ctx, f"[{name}] {line}" if many else line)

    files = [os.path.join(folder, n + ".log") for n in names]
    lines = []
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh.read().splitlines():
                    shown = show(f, line)
                    if shown is not None:
                        lines.append((line[:23], shown))
        except OSError:
            pass
    lines.sort(key=lambda tl: tl[0])     # the services' lines by their time
    n = int(opts.get("n") or (10 if opts.get("f") else 200))     # -e: at the end, as it is anyway
    for _, line in lines[-n:]:
        ctx.out(line + "\n")
    if opts.get("f"):
        first, ctx._out = ctx.text(), []
        s = _Follow(ctx, files, show)
        start = s.start
        s.start = lambda emit: (emit(first) if first else None, start(emit))
        return s
    return 0


class _FollowLog(Stream):
    def __init__(self, ctx):
        self.ctx, self._stop = ctx, None

    def start(self, emit):
        follow = getattr(self.ctx.host, "follow_logs", None)
        if follow:
            self._stop = follow(lambda line: emit(_colour(self.ctx, line) + "\n"))

    def stop(self):
        if self._stop:
            self._stop()


@command("dmesg", group="system", usage="dmesg [-w] [-n lines]")
def dmesg(ctx, args):
    opts, rest = options(args, flags="wH", values="n", long={"follow": "w"})
    if rest:
        raise UsageError(rest[0])
    lines = ctx.host.boot_log()
    if lines is None:
        ctx.err(ctx.t("dmesg.none"))
        return 1
    n = int(opts.get("n", 0) or 0)
    for line in (lines[-n:] if n else lines):
        ctx.out(_colour(ctx, line) + "\n")
    if opts.get("w"):
        first, ctx._out = ctx.text(), []
        s = _FollowLog(ctx)
        start = s.start
        s.start = lambda emit: (emit(first) if first else None, start(emit))
        return s
    return 0
