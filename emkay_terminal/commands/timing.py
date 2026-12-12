"""Time (terminal#9): sleep, watch, time."""
import shlex
import time

from .. import style
from . import Stream, UsageError, command, options


def _seconds(s):
    """5, 1.5, 2s, 3m, 1h → seconds."""
    mult = {"s": 1, "m": 60, "h": 3600}.get(s[-1:], None)
    try:
        return float(s[:-1]) * mult if mult else float(s)
    except ValueError:
        raise UsageError(s)


class _Sleep(Stream):
    def __init__(self, ctx, seconds):
        self.ctx, self.seconds, self._stop = ctx, seconds, None

    def start(self, emit):
        def done():
            self.stop()
            self.ctx.session.stream_done(0)
        self._stop = self.ctx.host.every(self.seconds, done)

    def stop(self):
        if self._stop:
            self._stop()
            self._stop = None


@command("sleep", group="terminal", usage="sleep seconds")
def sleep(ctx, args):
    if not args:
        raise UsageError("seconds")
    seconds = sum(_seconds(a) for a in args)
    return _Sleep(ctx, seconds) if seconds > 0 else 0


class _Watch(Stream):
    """watch: run a line again and again, drawing its output over the last."""

    def __init__(self, ctx, line, seconds):
        self.ctx, self.line, self.seconds, self._stop = ctx, line, seconds, None

    def draw(self):
        s = self.ctx.session
        head = self.ctx.t("watch.head", seconds=f"{self.seconds:g}", line=self.line)
        when = time.strftime("%H:%M:%S")
        pad = max(1, s.cols - len(head) - len(when))
        text = s.capture(self.line)
        rows = text.splitlines()[:max(1, s.rows - 3)]
        s.raw("\x1b[H\x1b[2J")
        s.screen(f"{style.DIM}{head}{' ' * pad}{when}{style.OFF}\n\n" + "\n".join(r[:s.cols] for r in rows) + "\n")

    def start(self, emit):
        self.draw()
        self._stop = self.ctx.host.every(self.seconds, self.draw)

    def stop(self):
        if self._stop:
            self._stop()
            self._stop = None


@command("watch", group="terminal", usage="watch [-n seconds] command…")
def watch(ctx, args):
    opts, rest = options(args, values="n", long={"interval": "n"})
    if not rest:
        raise UsageError("command")
    seconds = max(0.5, _seconds(opts.get("n", "2")))
    line = rest[0] if len(rest) == 1 else " ".join(shlex.quote(a) for a in rest)
    return _Watch(ctx, line, seconds)


@command("time", group="terminal", usage="time command…")
def time_(ctx, args):
    if not args:
        raise UsageError("command")
    line = " ".join(shlex.quote(a) for a in args)
    t0, c0 = time.perf_counter(), time.process_time()
    ctx.out(ctx.session.capture(line))
    real, cpu = time.perf_counter() - t0, time.process_time() - c0
    ctx.err(f"\nreal\t{real:.3f}s\ncpu\t{cpu:.3f}s")
    return getattr(ctx.session, "captured_status", 0)
