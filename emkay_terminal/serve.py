"""The terminal over OVOS' bus: for a page that shows it from somewhere else (Emkay Home).

    python -m emkay_terminal.serve [--until FILE] [--name NAME] [--restart-with TYPE]

runs where OVOS runs (ovos_core's container, in the house) and opens a
terminal for whoever asks on the bus. Each is `emkay-terminal` itself in a
pseudoterminal of its own – the same commands, on the real files, pip and
logs, and an installed program gets a real tty. The page's side is the
house's: this knows nothing of who may ask, so whoever puts it on the bus
decides (emkay-home#111), and the bus must be the machine's own.

    ovos.emkay_terminal.open   {sid, cols, rows, lang}  -> .response {ok} or {error}
    ovos.emkay_terminal.input  {sid, n, data}           keys, n counting from 0
    ovos.emkay_terminal.resize {sid, cols, rows}
    ovos.emkay_terminal.alive  {sid}                    now and then, or it is closed (LEASE)
    ovos.emkay_terminal.close  {sid}
    ovos.emkay_terminal.output {sid, n, data}           the screen, n counting from 0
    ovos.emkay_terminal.closed {sid}

`n` because ovos-bus-client hands each message to a thread of its own, so
two can overtake each other (Ordered puts them right again).

--until FILE: run only while FILE holds a time (seconds since 1970) that is
not past. When it is past or the file is gone, every terminal closes and
this ends – so switched off, nothing listens for a terminal at all.
"""
import argparse
import codecs
import logging
import os
import queue
import signal
import struct
import subprocess
import sys
import threading
import time

PREFIX = "ovos.emkay_terminal."
LOG = logging.getLogger("emkay-terminal")

#: seconds a terminal lives without an `alive` (the page closed, the network went)
LEASE = 60
#: how many at a time
MOST = 5
#: what the terminal's own process runs: its tty is its own first (no preexec_fn: this has threads)
_CHILD = ("import fcntl, sys, termios\n"
          "fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
          "from emkay_terminal.cli import main\n"
          "sys.exit(main())")


class Ordered:
    """Pieces numbered from 0, handed on in that order however they come."""

    def __init__(self, fn, most=1000):
        self.fn, self.most = fn, most
        self.next, self.early = 0, {}
        self.lock = threading.Lock()

    def put(self, n, piece):
        with self.lock:
            if n < self.next:
                return
            self.early[n] = piece
            if len(self.early) > self.most:      # one never came: go on from the first there is
                self.next = min(self.early)
            while self.next in self.early:
                self.fn(self.early.pop(self.next))
                self.next += 1


def _size(value, default):
    try:
        return max(2, min(500, int(value)))
    except (TypeError, ValueError):
        return default


class Window:
    """One terminal: a process with a pseudoterminal, its keys in and its screen out."""

    def __init__(self, sid, cols, rows, lang, say, gone, env=None):
        self.sid, self.say, self.gone = sid, say, gone
        self.seen = time.monotonic()
        self.closed = False
        self._keys = queue.Queue()
        self.input = Ordered(self._keys.put)
        self.fd, slave = os.openpty()
        try:
            self.resize(cols, rows)
            argv = [sys.executable, "-c", _CHILD] + (["--lang", lang] if lang else [])
            self.proc = subprocess.Popen(
                argv, stdin=slave, stdout=slave, stderr=slave, start_new_session=True, close_fds=True,
                cwd=os.path.expanduser("~"),
                env={**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor", **(env or {})})
        except Exception:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)
        threading.Thread(target=self._write, daemon=True).start()
        threading.Thread(target=self._read, daemon=True).start()

    def resize(self, cols, rows):
        import fcntl
        import termios
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", _size(rows, 24), _size(cols, 80), 0, 0))

    def _write(self):
        while True:
            data = self._keys.get()
            if data is None:
                return
            data = data.encode("utf-8", "replace")
            try:
                while data:
                    data = data[os.write(self.fd, data):]
            except OSError:
                return

    def _read(self):
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        n = 0
        while True:
            try:
                data = os.read(self.fd, 65536)
            except OSError:           # the program is gone (EIO)
                data = b""
            if not data:
                break
            text = decode(data)
            if text:
                self.say(self.sid, n, text)
                n += 1
            time.sleep(0.01)          # what comes in the meantime goes along: fewer, larger messages
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self._keys.put(None)
        for sig, wait in ((signal.SIGHUP, 2), (signal.SIGKILL, 2)):
            if self.proc.poll() is not None:
                break
            try:
                os.killpg(self.proc.pid, sig)
                self.proc.wait(wait)
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.gone(self.sid)


class Terminals:
    """The terminals that are open, asked for on the bus."""

    def __init__(self, bus, message_class, env=None):
        self.bus, self.Message, self.env = bus, message_class, env
        self.windows = {}
        self.lock = threading.Lock()
        for name in ("open", "input", "resize", "alive", "close"):
            bus.on(PREFIX + name, getattr(self, "on_" + name))

    def _say(self, sid, n, text):
        self.bus.emit(self.Message(PREFIX + "output", {"sid": sid, "n": n, "data": text}))

    def _gone(self, sid):
        with self.lock:
            self.windows.pop(sid, None)
        self.bus.emit(self.Message(PREFIX + "closed", {"sid": sid}))

    def _window(self, message):
        w = self.windows.get(message.data.get("sid"))
        if w:
            w.seen = time.monotonic()
        return w

    def on_open(self, message):
        d = message.data
        sid = d.get("sid")
        with self.lock:
            if not sid or not isinstance(sid, str) or sid in self.windows:
                error = "sid"
            elif len(self.windows) >= MOST:
                error = "many"
            else:
                try:
                    self.windows[sid] = Window(sid, d.get("cols"), d.get("rows"), d.get("lang"),
                                               self._say, self._gone, self.env)
                    error = None
                except Exception as e:  # noqa: BLE001 - whoever asked is told
                    LOG.exception("a terminal could not be opened")
                    error = str(e) or type(e).__name__
        self.bus.emit(message.response({"error": error} if error else {"ok": True}))

    def on_input(self, message):
        w = self._window(message)
        if w and isinstance(message.data.get("n"), int):
            w.input.put(message.data["n"], str(message.data.get("data") or ""))

    def on_resize(self, message):
        w = self._window(message)
        if w:
            try:
                w.resize(message.data.get("cols"), message.data.get("rows"))
            except OSError:           # just closed
                pass

    def on_alive(self, message):
        self._window(message)

    def on_close(self, message):
        w = self._window(message)
        if w:
            w.close()

    def sweep(self):
        """Close the ones nobody looks at any more."""
        for w in list(self.windows.values()):
            if time.monotonic() - w.seen > LEASE:
                w.close()

    def close(self):
        for w in list(self.windows.values()):
            w.close()


def allowed(path) -> bool:
    """Is it still on? (--until)"""
    try:
        with open(path, encoding="utf-8") as f:
            return float(f.read().strip()) > time.time()
    except (OSError, ValueError):
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m emkay_terminal.serve", description="Emkay Terminal over OVOS' bus.")
    ap.add_argument("--until", help="run only while this file holds a time that is not past")
    ap.add_argument("--name", help="the name in the prompt (emkay@NAME)")
    ap.add_argument("--restart-with", help="the bus message that starts OVOS again, for `reboot`")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    def on():
        return not args.until or allowed(args.until)

    if on():
        from ovos_bus_client import MessageBusClient
        from ovos_bus_client.message import Message
        env = {k: v for k, v in (("EMKAY_TERMINAL_NAME", args.name),
                                 ("EMKAY_TERMINAL_RESTART", args.restart_with)) if v}
        bus = MessageBusClient()
        terminals = Terminals(bus, Message, env)
        bus.run_in_thread()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        LOG.info("a terminal can be opened over the bus")
        try:
            while on():
                time.sleep(2)
                terminals.sweep()
        except KeyboardInterrupt:
            pass
        finally:
            terminals.close()
            bus.close()
        LOG.info("no terminal over the bus any more")
    if args.until and not on():
        try:
            os.remove(args.until)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
