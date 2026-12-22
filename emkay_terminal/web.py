"""Emkay Terminal in a page: the window, and its way to the terminal over OVOS' bus.

    python -m emkay_terminal.web --port 8091 --tokens FILE [--until FILE] [--bind 0.0.0.0]

The terminal itself is `python -m emkay_terminal.serve`, where OVOS runs. This is
the other half, which every place that shows it uses – Emkay Home's page, an
Emkay on a device (emkay-bootable) – so the window and its words are one:

    GET /                 the window (xterm.js), ?t=TOKEN&back=URL&lang=da
    GET /xterm/…          xterm.js and its addons (MIT, tools/fetch_xterm.py)
    WS  /ws?t=TOKEN       the terminal: page -> {"open": {cols, rows, lang}} |
                          {"data": keys} | {"size": [cols, rows]}; here -> {"data":
                          screen}; closed with 4001 (Emkay Dev is off), 4003 (it
                          could not be opened), 4004 (no such token) or 1000 (exit)

Who may open one is the host's to say, not this: it writes a one-time token in
--tokens (one per line) for someone it let in, and the window brings it here;
a token is taken out of the file when it is used, and works once. --until as
serve's: only while that file holds a time that is not past.

`Bridge` is the bus half alone, for a host with its own web server (tornado in
Emkay Home): `Bridge(bus).open(say, ended, loop)` gives a `Window` with
`start(cols, rows, lang)`, `input`, `resize`, `alive` and `close`.
"""
import argparse
import asyncio
import json
import mimetypes
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PREFIX = "ovos.emkay_terminal."
HERE = Path(__file__).parent / "web"
#: how long the first terminal may take to come (serve may be on its way)
PATIENCE = 60


class Bridge:
    """The page's side of `emkay_terminal.serve`, on a bus the host gives."""

    def __init__(self, bus):
        self.bus = bus
        self.open_ = {}
        bus.on(PREFIX + "output", self._output)
        bus.on(PREFIX + "closed", self._closed)

    def _emit(self, name, **data):
        from ovos_bus_client.message import Message
        self.bus.emit(Message(PREFIX + name, data))

    def _ask(self, name, data, timeout=2):
        from ovos_bus_client.message import Message
        reply = self.bus.wait_for_response(Message(PREFIX + name, data), PREFIX + name + ".response",
                                           timeout=timeout)
        return reply.data if reply else None

    def _output(self, message):
        w = self.open_.get(message.data.get("sid"))
        if w:
            w._output(message.data.get("n"), message.data.get("data") or "")

    def _closed(self, message):
        w = self.open_.get(message.data.get("sid"))
        if w:
            w.gone()

    def open(self, say, ended, loop=None):
        return Window(self, say, ended, loop or asyncio.get_running_loop())


class Window:
    """One terminal between a page and serve. `say(text)` and `ended()` are called on `loop`."""

    def __init__(self, bridge, say, ended, loop):
        self.bridge, self.say, self.ended, self.loop = bridge, say, ended, loop
        self.sid = secrets.token_urlsafe(16)
        self.keys = 0                   # numbers the keys, as the screen's pieces are numbered:
        self.next, self.early = 0, {}   # the bus may turn two messages round
        self.lock = threading.Lock()

    def _start(self, cols, rows, lang, alive):
        end = time.monotonic() + PATIENCE
        tries = 0
        while time.monotonic() < end and self.sid in self.bridge.open_ and alive():
            tries += 1
            got = self.bridge._ask("open", {"sid": self.sid, "cols": cols, "rows": rows, "lang": lang})
            if got is None:
                continue
            error = got.get("error")
            if not error or (error == "sid" and tries > 1):     # "sid": an earlier ask came through after all
                return None
            return str(error)
        return "no answer"

    async def start(self, cols, rows, lang, alive=lambda: True):
        """None, or why not."""
        self.bridge.open_[self.sid] = self
        error = await self.loop.run_in_executor(None, self._start, cols, rows, lang, alive)
        if error:
            self.bridge.open_.pop(self.sid, None)
        return error

    def _output(self, n, text):
        if not isinstance(n, int):
            return
        with self.lock:
            if n < self.next:
                return
            self.early[n] = text
            while self.next in self.early:
                self.loop.call_soon_threadsafe(self.say, self.early.pop(self.next))
                self.next += 1

    def input(self, text):
        self.bridge._emit("input", sid=self.sid, n=self.keys, data=text)
        self.keys += 1

    def resize(self, cols, rows):
        self.bridge._emit("resize", sid=self.sid, cols=cols, rows=rows)

    def alive(self):
        self.bridge._emit("alive", sid=self.sid)

    def gone(self):
        if self.bridge.open_.pop(self.sid, None):
            self.loop.call_soon_threadsafe(self.ended)

    def close(self):
        if self.bridge.open_.pop(self.sid, None):
            self.bridge._emit("close", sid=self.sid)


def on(until):
    """--until as serve's: a time in the file that is not past."""
    if not until:
        return True
    try:
        return float(Path(until).read_text().strip()) > time.time()
    except (OSError, ValueError):
        return False


def take(tokens, token):
    """Is it one of the host's tokens? Then it is used up."""
    if not token or not tokens:
        return False
    path = Path(tokens)
    try:
        lines = path.read_text().split()
    except OSError:
        return False
    if token not in lines:
        return False
    lines.remove(token)
    path.write_text("".join(t + "\n" for t in lines))
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m emkay_terminal.web", description="Emkay Terminal's window, for a page.")
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--tokens", required=True, help="one-time tokens the host writes, one per line")
    ap.add_argument("--until", help="run only while this file holds a time that is not past")
    args = ap.parse_args(argv)

    from ovos_bus_client import MessageBusClient
    from websockets.asyncio.server import serve
    from websockets.datastructures import Headers
    from websockets.http11 import Response

    bus = MessageBusClient()
    bus.run_in_thread()
    bus.connected_event.wait(30)
    bridge = Bridge(bus)

    def page(connection, request):
        path = urlsplit(request.path).path
        if path == "/ws":
            return None
        rel = "terminal.html" if path in ("/", "/index.html") else path.lstrip("/")
        f = (HERE / rel).resolve()
        if not str(f).startswith(str(HERE.resolve()) + "/") or not f.is_file():
            return Response(404, "Not Found", Headers([("Content-Type", "text/plain")]), b"not here\n")
        kind = mimetypes.guess_type(f.name)[0] or ("text/javascript" if f.suffix == ".mjs" else "application/octet-stream")
        body = f.read_bytes()
        return Response(200, "OK", Headers([("Content-Type", kind), ("Content-Length", str(len(body))),
                                            ("Cache-Control", "no-cache")]), body)

    async def terminal(ws):
        q = parse_qs(urlsplit(ws.request.path).query)
        if not on(args.until):
            return await ws.close(4001)
        if not take(args.tokens, (q.get("t") or [""])[0]):
            return await ws.close(4004)
        loop = asyncio.get_running_loop()
        window = None

        def say(text):
            asyncio.ensure_future(ws.send(json.dumps({"data": text})))

        def ended():
            asyncio.ensure_future(ws.close(1000 if on(args.until) else 4001))

        async def keep():
            while True:
                await asyncio.sleep(5)
                if not on(args.until):
                    return await ws.close(4001)
                if window:
                    window.alive()

        keeper = asyncio.create_task(keep())
        try:
            async for raw in ws:
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(m, dict):
                    continue
                if "open" in m and window is None:
                    o = m["open"] if isinstance(m["open"], dict) else {}
                    window = bridge.open(say, ended, loop)
                    if await window.start(o.get("cols"), o.get("rows"), o.get("lang"), lambda: on(args.until)):
                        window = None
                        return await ws.close(4003 if on(args.until) else 4001)
                elif window and isinstance(m.get("data"), str):
                    window.input(m["data"])
                elif window and isinstance(m.get("size"), list) and len(m["size"]) == 2:
                    window.resize(*m["size"])
        finally:
            keeper.cancel()
            if window:
                window.close()

    async def run():
        async with serve(terminal, args.bind, args.port, process_request=page):
            while on(args.until):
                await asyncio.sleep(10)

    print(f"Emkay Terminal's window on port {args.port}", flush=True)
    asyncio.run(run())
    bus.close()


if __name__ == "__main__":
    main()
