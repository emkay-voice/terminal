"""The commands, and how one is made.

A command is a function `fn(ctx, args)` registered with @command. It writes
with ctx.out (which may go on down a pipe) and ctx.err (always to the
screen), reads piped input from ctx.stdin, and returns:

  - an exit status (0 or None for success), or
  - a Stream – output that keeps coming (tail -f, bus listen) until Ctrl+C, or
  - an App – something that takes over the screen and the keys (less, nano).
"""
from dataclasses import dataclass

REGISTRY = {}


@dataclass
class Command:
    name: str
    fn: callable
    group: str = "other"
    usage: str = ""
    aliases: tuple = ()
    #: a line for help when the terminal's own words have none (a command from a plugin)
    help: str = ""
    #: -h is one of its own options (df -h, free -h): only --help shows the help
    h_flag: bool = False
    #: Tab for its arguments: complete(session, args_before, word) -> [words], or None for files
    complete: callable = None


def command(name, group="other", usage="", aliases=(), help="", h_flag=False, complete=None):
    """Register a command. Skills and plugins use this too, from a module named in
    their `emkay.terminal.command` entry point (terminal#6)."""
    def wrap(fn):
        cmd = Command(name, fn, group, usage or name, tuple(aliases), help, h_flag, complete)
        REGISTRY[name] = cmd
        for a in aliases:
            REGISTRY[a] = cmd
        return fn
    return wrap


class Stream:
    """Output that keeps coming until stop(). start(emit) begins it; emit(text) writes."""

    def start(self, emit):
        raise NotImplementedError

    def stop(self):
        pass


class Later(Stream):
    """Something that takes a while – an install, loading a skill – without
    holding the terminal: `work` is a result or an awaitable (Emkay's Host
    answers with coroutines, which asyncio runs on the page's event loop);
    on_result(result, emit) says what came of it and returns the exit status.
    Ctrl+C stops waiting."""

    def __init__(self, ctx, work, on_result):
        self.ctx, self.work, self.on_result = ctx, work, on_result
        self.future = None

    def start(self, emit):
        import asyncio
        import inspect
        if not inspect.isawaitable(self.work):
            return self._finish(emit, result=self.work)
        self.future = asyncio.ensure_future(self.work)
        self.future.add_done_callback(lambda f: self._finish(emit, future=f))

    def _finish(self, emit, result=None, future=None):
        if future is not None:
            if future.cancelled():
                return
            try:
                result = future.result()
            except Exception as e:
                emit(f"{type(e).__name__}: {e}\n")
                return self.ctx.session.stream_done(1)
        try:
            status = self.on_result(result, emit) or 0
        except Exception as e:
            emit(f"{type(e).__name__}: {e}\n")
            status = 1
        self.ctx.session.stream_done(status)

    def stop(self):
        if self.future is not None and not self.future.done():
            self.future.cancel()


class Steps(Stream):
    """Work that takes a while, in small steps: the terminal shows it is working
    and Ctrl+C stops it.

    `steps` is a generator; each step does a bit and yields text to show (or None).
    In Emkay a step runs per turn of the event loop, so the page's keys – Ctrl+C –
    get through between them; Python there has one thread, and work done in one go
    would hold everything until it is done. On a real machine, with no loop here,
    the steps simply run. done(emit) gives the exit status at the end.
    """
    SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    #: the spinner shows once it has taken this long
    SHOW_AFTER = 0.4

    def __init__(self, ctx, steps, done=None):
        self.ctx, self.steps, self.done = ctx, steps, done
        self.task = None
        self._spun = False

    def start(self, emit):
        import asyncio
        try:
            asyncio.get_running_loop()
        except RuntimeError:          # a real machine's terminal: straight on
            for out in self.steps:
                if out:
                    emit(out)
            return self._end(emit)
        self.task = asyncio.ensure_future(self._run(emit))

    def _spin(self, n):
        if self.ctx.tty:
            self.ctx.session.raw(f"\r{self.SPIN[n % len(self.SPIN)]} ")
            self._spun = True

    def _unspin(self):
        if self._spun:
            self.ctx.session.raw("\r\x1b[K")
            self._spun = False

    async def _run(self, emit):
        import asyncio
        import time
        t0, n = time.monotonic(), 0
        try:
            for out in self.steps:
                if out:
                    self._unspin()
                    emit(out)
                n += 1
                if time.monotonic() - t0 > self.SHOW_AFTER:
                    self._spin(n)
                await asyncio.sleep(0)    # the page's messages – keys, Ctrl+C – get through
        except asyncio.CancelledError:
            self._unspin()
            raise
        except Exception as e:
            self._unspin()
            emit(f"{type(e).__name__}: {e}\n")
            return self.ctx.session.stream_done(1)
        self._unspin()
        self._end(emit)

    def _end(self, emit):
        try:
            status = (self.done(emit) if self.done else 0) or 0
        except Exception as e:
            emit(f"{type(e).__name__}: {e}\n")
            status = 1
        self.ctx.session.stream_done(status)

    def stop(self):
        if self.task is not None and not self.task.done():
            self.task.cancel()
        self._unspin()
        try:
            self.steps.close()
        except Exception:
            pass


class App:
    """Takes over the screen and the keys until it calls session.app_done()."""

    def start(self, session):
        raise NotImplementedError

    def key(self, key: str):
        pass

    def resize(self, cols: int, rows: int):
        pass


def skill_ids(session, args, word):
    """Tab for a skill id (emkay skills reload, kill, ovos-commands, issue)."""
    return sorted(s for s in session.fs.skills() if s.startswith(word))


class UsageError(Exception):
    """Wrong options: the command's usage is shown."""


def options(args, flags="", values="", long=None):
    """Split args into (options, operands).

    flags: letters that are on/off (-l -a, or -la); values: letters that take
    a value (-n 5, -n5). long maps --names to a letter. A plain number like
    -20 counts as -n 20 when "n" is in values (head -20).
    """
    long = long or {}
    opts, rest, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            rest += args[i + 1:]
            break
        if a.startswith("--") and len(a) > 2:
            name, _, val = a[2:].partition("=")
            letter = long.get(name)
            if not letter:
                raise UsageError(a)
            if letter in values:
                if not val:
                    i += 1
                    if i >= len(args):
                        raise UsageError(a)
                    val = args[i]
                opts[letter] = val
            else:
                opts[letter] = True
        elif a.startswith("-") and len(a) > 1:
            if a[1:].isdigit() and "n" in values:
                opts["n"] = a[1:]
            else:
                j = 1
                while j < len(a):
                    c = a[j]
                    if c in values:
                        val = a[j + 1:]
                        if not val:
                            i += 1
                            if i >= len(args):
                                raise UsageError(a)
                            val = args[i]
                        opts[c] = val
                        break
                    if c not in flags:
                        raise UsageError(a)
                    opts[c] = True
                    j += 1
        else:
            rest.append(a)
        i += 1
    return opts, rest


#: the entry point group skills and plugins add commands with (terminal#6):
#:   [project.entry-points."emkay.terminal.command"]
#:   teacher = "ovos_teacher_core.terminal"        # a module that uses @command
#:   progress = "ovos_teacher_core.terminal:progress"   # or one function, named by the entry point
GROUP = "emkay.terminal.command"
_loaded = False
#: entry points that failed to load: {name: why} (shown by `help --plugins`)
FAILED = {}
#: the commands that came from a package: {entry point's name}
_plugins = set()


def load_builtin():
    from . import (autostart_cmd, bus, clip, core, edit, emkay, explain, files, fun, git, jq, journal, look, mount, net, ovos,  # noqa: F401
                   pip, pastebin, python, script, share, shellcmds, transfer, xray, system, text, timing)
    load_plugins()


def load_plugins(again=False):
    """Commands from installed packages; built-in ones win a name clash.
    again=True: pip changed something. What it brought is a command at once,
    and what it took away is gone (terminal#75)."""
    global _loaded
    if _loaded and not again:
        return
    _loaded = True
    import importlib
    from importlib import metadata
    importlib.invalidate_caches()
    try:
        eps = metadata.entry_points(group=GROUP)
    except TypeError:   # Python < 3.10
        eps = metadata.entry_points().get(GROUP, [])
    eps = list(eps)
    for name in _plugins - {ep.name for ep in eps}:
        REGISTRY.pop(name, None)
        _plugins.discard(name)
    FAILED.clear()
    for ep in eps:
        if ep.name in _plugins and ep.name in REGISTRY:
            continue
        before = set(REGISTRY)
        try:
            obj = ep.load()
        except Exception as e:
            FAILED[ep.name] = f"{type(e).__name__}: {e}"
            continue
        if callable(obj) and ep.name not in REGISTRY and not any(c.fn is obj for c in REGISTRY.values()):
            REGISTRY[ep.name] = Command(ep.name, obj, "plugins", ep.name, (), (obj.__doc__ or "").strip().split("\n")[0])
        if ep.name in set(REGISTRY) - before:
            _plugins.add(ep.name)


def one_name(on, window=30):
    """`on(m)` for a bus.listen(), with each message once and under its
    Mycroft-era name. OpenVoiceOS' specs give the old bus names new ovos.*
    ones: a stable OVOS sends the old, an alpha one both (Emkay's too, where a
    message comes on only after its handlers ran - hence the long window). The
    second is a copy and is left out (ovos-bus-names); `bus listen` shows the
    bus as it is."""
    from ovos_bus_names import Mirror, legacy
    mirror = Mirror(window)

    def heard(m):
        t = m.get("type")
        if not t:
            return on(m)
        if mirror.is_copy(t, m.get("data"), m.get("context")):
            return None
        return on(m if legacy(t) == t else {**m, "type": legacy(t)})
    return heard
