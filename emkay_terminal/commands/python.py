"""python (terminal#7): a real Python prompt in the OVOS that is running.

In Emkay it is Emkay's own Python – the skills, the bus and the settings are
right there. Ready: `bus` (send/listen, as the terminal's bus commands use),
`Message`, `config` (OVOS' settings), `skills` (the installed ones: id ->
folder) and `host`. `python -c "code"` and `python file.py [args]` run once.
Ctrl+D or exit() leaves it.
"""
import code
import contextlib
import io
import sys

from .. import style
from . import App, UsageError, command, options


def _namespace(ctx):
    ns = {"__name__": "__console__", "host": ctx.host, "skills": dict(ctx.fs.skills())}
    try:
        ns["bus"] = ctx.host.bus()
    except Exception:
        ns["bus"] = None
    try:
        from ovos_bus_client.message import Message
        ns["Message"] = Message
    except ImportError:
        pass
    try:
        from ovos_config import Configuration
        ns["config"] = Configuration()
    except Exception:
        pass
    return ns


class _Out(io.TextIOBase):
    def __init__(self, write):
        self._write = write

    def write(self, text):
        self._write(text)
        return len(text)


class _Exit(SystemExit):     # code.InteractiveConsole prints any other exception and goes on
    pass


class Repl(App):
    """A line editor around code.InteractiveConsole."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.ns = _namespace(ctx)
        self.ns["exit"] = self.ns["quit"] = self._quit
        self.console = code.InteractiveConsole(self.ns)
        self.line, self.pos, self.more = "", 0, False
        self.history, self.at = [], None

    def _quit(self, *_):
        raise _Exit()

    def start(self, session):
        self.s = session
        ready = ", ".join(k for k in ("bus", "Message", "config", "skills", "host") if self.ns.get(k) is not None)
        session.screen(f"Python {sys.version.split()[0]} – {self.ctx.t('python.ready', names=ready)}\n")
        self.prompt()

    def prompt(self):
        p = "... " if self.more else ">>> "
        self.s.raw("\r\x1b[K" + style.ACCENT + p + style.OFF + self.line + ("\x1b[%dD" % (len(self.line) - self.pos) if self.pos < len(self.line) else ""))

    def run(self, line):
        out = _Out(self.s.screen)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.more = self.console.push(line)
        except (_Exit, SystemExit):
            self.s.screen("\n")
            return self.s.app_done(0)
        self.prompt()

    def key(self, k):
        if k == "enter":
            line, self.line, self.pos, self.at = self.line, "", 0, None
            if line.strip():
                self.history.append(line)
            self.s.screen("\n")
            return self.run(line)
        if k in ("ctrl-d",) and not self.line:
            self.s.screen("\n")
            return self.s.app_done(0)
        if k == "ctrl-c":
            self.console.resetbuffer()
            self.line, self.pos, self.more = "", 0, False
            self.s.screen("^C\nKeyboardInterrupt\n")
        elif k == "backspace" and self.pos:
            self.line = self.line[:self.pos - 1] + self.line[self.pos:]
            self.pos -= 1
        elif k == "delete":
            self.line = self.line[:self.pos] + self.line[self.pos + 1:]
        elif k == "left":
            self.pos = max(0, self.pos - 1)
        elif k == "right":
            self.pos = min(len(self.line), self.pos + 1)
        elif k in ("home", "ctrl-a"):
            self.pos = 0
        elif k in ("end", "ctrl-e"):
            self.pos = len(self.line)
        elif k in ("up", "down") and self.history:
            if k == "up":
                self.at = len(self.history) - 1 if self.at is None else max(0, self.at - 1)
            elif self.at is not None:
                self.at = self.at + 1 if self.at + 1 < len(self.history) else None
            self.line = self.history[self.at] if self.at is not None else ""
            self.pos = len(self.line)
        elif k == "tab":
            self.line = self.line[:self.pos] + "    " + self.line[self.pos:]
            self.pos += 4
        elif len(k) == 1:
            self.line = self.line[:self.pos] + k + self.line[self.pos:]
            self.pos += 1
        self.prompt()


def _run_code(ctx, source, name, argv):
    ns = _namespace(ctx)
    ns["__name__"] = "__main__"
    out = _Out(ctx.out)
    saved = sys.argv
    sys.argv = [name] + list(argv)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            exec(compile(source, name, "exec"), ns)
        return 0
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception:
        import traceback
        ctx.out(traceback.format_exc())
        return 1
    finally:
        sys.argv = saved


@command("python", group="ovos", usage='python [-c "code" | file.py [args…]]', aliases=("python3",))
def python(ctx, args):
    opts, rest = options(args, values="c")
    if "c" in opts:
        return _run_code(ctx, opts["c"], "<string>", rest)
    if rest:
        if not ctx.fs.exists(rest[0]):
            ctx.err(ctx.t("no_such", cmd="python", path=rest[0]))
            return 2
        return _run_code(ctx, ctx.fs.read_text(rest[0]), rest[0], rest[1:])
    if ctx.stdin:
        return _run_code(ctx, ctx.stdin, "<stdin>", [])
    if not ctx.tty:
        raise UsageError("-c")
    return Repl(ctx)
