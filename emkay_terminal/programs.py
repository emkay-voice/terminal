"""Installed programs as commands (terminal#49).

A command the terminal doesn't know is looked up among the installed
packages' console scripts (`pip install ovos-tui-client`, then `ovos-tui`).

On a real machine it runs as a program of its own, on the machine's tty
(Host.run_program). In Emkay there are no programs to start – one
WebAssembly Python – so it runs in-process, in the terminal's own Python:

* its output goes to the terminal, sys.argv and sys.exit act as for a program;
* a `MessageBusClient()` it makes is the bus of the OVOS the terminal is in
  (Host.bus_client(): in Emkay the in-process bus, which has no websocket);
* a Textual app draws in the terminal: `App.run()` hands the app to the
  session, which runs it with `run_async()` and its own driver
  (textual_driver.py), full screen like nano and top.
"""
import contextlib
import io
import sys
from importlib import metadata

from .commands import App

#: the group console scripts are in
GROUP = "console_scripts"


_known = None


def forget():
    """A package was installed or removed: look again next time (pip)."""
    global _known
    _known = None


def scripts() -> dict:
    """{name: entry point} of every installed console script (the first found wins).
    Kept until pip changes something: reading every package's entry points costs."""
    global _known
    if _known is not None:
        return _known
    out = {}
    try:
        eps = metadata.entry_points(group=GROUP)
    except TypeError:   # Python < 3.10
        eps = metadata.entry_points().get(GROUP, [])
    for ep in eps:
        out.setdefault(ep.name, ep)
    _known = out
    return out


def find(name: str):
    return scripts().get(name)


class _Out(io.TextIOBase):
    def __init__(self, write):
        self._write = write

    def write(self, text):
        self._write(text)
        return len(text)

    def isatty(self):
        return False


class _Detach(BaseException):
    """App.run() in a program run in-process: the session takes the app from here."""

    def __init__(self, app, mouse=True):
        super().__init__()
        self.app, self.mouse = app, mouse


class _KeptBus:
    """The host's bus, as a program's MessageBusClient: everything but closing it."""

    def __init__(self, bus):
        self._bus = bus

    def __getattr__(self, name):
        return getattr(self._bus, name)

    def run_in_thread(self, *a, **k):
        ev = getattr(self._bus, "connected_event", None)
        if ev is not None and hasattr(ev, "set"):
            ev.set()
        return None

    def run_forever(self, *a, **k):
        return None

    def close(self, *a, **k):
        return None   # the OVOS the terminal is in goes on


@contextlib.contextmanager
def _host_bus(host):
    """A MessageBusClient made in here is the host's bus (Emkay: the in-process one)."""
    raw = host.bus_client() if hasattr(host, "bus_client") else None
    if raw is None:
        yield
        return
    kept = _KeptBus(raw)

    class HostBusClient:
        def __new__(cls, *a, **k):
            return kept

    saved = []
    for name in ("ovos_bus_client", "ovos_bus_client.client", "ovos_bus_client.client.client"):
        mod = sys.modules.get(name)
        if mod is None:
            try:
                mod = __import__(name, fromlist=["MessageBusClient"])
            except Exception:
                continue
        if hasattr(mod, "MessageBusClient"):
            saved.append((mod, mod.MessageBusClient))
            mod.MessageBusClient = HostBusClient
    try:
        yield
    finally:
        for mod, cls in saved:
            mod.MessageBusClient = cls


@contextlib.contextmanager
def _textual_here(session):
    """A Textual app made in here draws in the session; its run() hands it over."""
    try:
        from textual.app import App as TApp
    except Exception:
        yield
        return
    from .textual_driver import driver_for
    driver = driver_for(session)

    def run(self, *, headless=False, inline=False, inline_no_clear=False, mouse=True,
            size=None, auto_pilot=None, **_):
        self.driver_class = driver
        raise _Detach(self, mouse)

    saved = TApp.run, TApp.get_driver_class
    TApp.run = run
    TApp.get_driver_class = lambda self: driver
    try:
        yield
    finally:
        TApp.run, TApp.get_driver_class = saved


def run(ctx, name: str, ep, args: list):
    """Run a console script; an int (its exit status) or, for a Textual app, an App."""
    host = ctx.host
    if hasattr(host, "run_program"):
        status = host.run_program(ctx, name, ep, list(args))
        if status is not None:
            return status
    out = _Out(ctx.out)
    saved_argv = sys.argv
    sys.argv = [name] + list(args)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                _host_bus(host), _textual_here(ctx.session):
            try:
                result = ep.load()()
            except _Detach as d:
                return TextualApp(d.app, d.mouse)
        return result if isinstance(result, int) else 0
    except SystemExit as e:
        if isinstance(e.code, int) or e.code is None:
            return e.code or 0
        ctx.err(f"{e.code}\n")
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception:
        import traceback
        ctx.err(traceback.format_exc())
        return 1
    finally:
        sys.argv = saved_argv


@contextlib.contextmanager
def _one_thread():
    """Textual's call_from_thread() from a "thread" that is the app's own.

    In Emkay a thread worker's body runs on the event loop, the app's thread
    (browser.py: Python there has one thread), where Textual refuses
    call_from_thread(). There the callback is simply called.
    """
    import inspect
    import threading
    from textual.app import App as TApp
    made = TApp.call_from_thread

    def call_from_thread(self, callback, *args, **kwargs):
        # in Emkay a "thread" has an ident of its own (browser.py), but it is the one thread
        one = sys.platform == "emscripten" or getattr(self, "_thread_id", None) == threading.get_ident()
        if not one:
            return made(self, callback, *args, **kwargs)
        context = getattr(self, "_context", None)
        with (context() if context else contextlib.nullcontext()):
            result = callback(*args, **kwargs)
        if inspect.isawaitable(result):
            import asyncio
            return asyncio.ensure_future(result)
        return result
    TApp.call_from_thread = call_from_thread
    try:
        yield
    finally:
        TApp.call_from_thread = made


class _Screen(io.TextIOBase):
    """Text for the session: what Textual prints of an error when it stops."""

    def __init__(self, session):
        self.s = session

    def write(self, text):
        self.s.screen(text)
        return len(text)

    def isatty(self):
        return True


class TextualApp(App):
    """A Textual app full screen in the session, until it exits."""

    raw = True   # Session.feed hands it the keys as they come (escape sequences and all)

    def __init__(self, app, mouse=True):
        self.app, self.mouse = app, mouse
        self.task = None

    def start(self, session):
        import asyncio
        self.s = session
        self.task = asyncio.get_event_loop().create_task(self._run())

    async def _run(self):
        status, failed = 0, None
        try:
            # an error it stops on is printed here, not on Emkay's stderr (the browser console)
            from rich.console import Console
            self.app.error_console = Console(file=_Screen(self.s), force_terminal=True,
                                             color_system="truecolor", width=self.s.cols)
        except Exception:
            pass
        try:
            with _one_thread():
                await self.app.run_async(mouse=self.mouse, size=(self.s.cols, self.s.rows))
            status = self.app.return_code or 0
        except Exception:
            import traceback
            failed, status = traceback.format_exc(), 1
        self.s.raw("\x1b[?1049l\x1b[?25h")
        if failed:
            self.s.screen(failed)
        self.s.app_done(status)

    def data(self, data: str):
        driver = getattr(self.app, "_driver", None)
        if driver is not None and hasattr(driver, "feed"):
            driver.feed(data)

    def resize(self, cols, rows):
        driver = getattr(self.app, "_driver", None)
        if driver is not None and hasattr(driver, "resize"):
            driver.resize(cols, rows)
