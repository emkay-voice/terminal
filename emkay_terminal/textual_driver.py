"""A Textual driver that draws in a terminal Session (terminal#49).

What a Textual app writes goes to the session (xterm.js in Emkay); the keys,
mouse and pastes the session gets are parsed with Textual's own XTermParser.
Everything happens on the event loop: no input thread, no writer thread –
Emkay's Python has no threads.
"""
from textual import events
from textual._xterm_parser import XTermParser
from textual.driver import Driver
from textual.geometry import Size

#: a lone ESC is a key once this much time has passed without more of a sequence
ESC_DELAY = 0.1


class SessionDriver(Driver):
    session = None   # set by driver_for()

    def __init__(self, app, *, debug=False, mouse=True, size=None):
        super().__init__(app, debug=debug, mouse=mouse, size=size)
        try:
            self._parser = XTermParser()
        except TypeError:   # Textual before 1.0: XTermParser(more_data, debug)
            self._parser = XTermParser(lambda: False, debug)
        self._input = True
        self._tick = None

    # -- out --------------------------------------------------------------------------

    def write(self, data: str) -> None:
        self.session.raw(data)

    def flush(self) -> None:
        pass

    def send_message(self, message) -> None:
        # one thread: straight onto the app's loop
        self._loop.create_task(self._app._post_message(message))

    def start_application_mode(self) -> None:
        self.write("\x1b[?1049h")            # the alternate screen
        if self._mouse:
            self.write("\x1b[?1000h\x1b[?1003h\x1b[?1006h")
        self.write("\x1b[?25l")              # no cursor
        self.write("\x1b[?2004h")            # bracketed paste
        self._send_size(self.session.cols, self.session.rows)

    def disable_input(self) -> None:
        self._input = False

    def stop_application_mode(self) -> None:
        self.disable_input()
        if self._mouse:
            self.write("\x1b[?1000l\x1b[?1003l\x1b[?1006l")
        self.write("\x1b[?2004l\x1b[?1049l\x1b[?25h")

    # -- in ---------------------------------------------------------------------------

    def feed(self, data: str) -> None:
        """Keys, mouse and pastes, as the terminal sends them."""
        if not self._input:
            return
        for event in self._parser.feed(data):
            self.process_message(event)
        if self._tick is not None:
            self._tick.cancel()
        self._tick = self._loop.call_later(ESC_DELAY, self._ticked)

    def _ticked(self):
        self._tick = None
        tick = getattr(self._parser, "tick", None)
        if tick and self._input:
            for event in tick():
                self.process_message(event)

    def resize(self, cols: int, rows: int) -> None:
        self._send_size(cols, rows)

    def _send_size(self, cols, rows):
        size = Size(cols, rows)
        self.send_message(events.Resize(size, size))


def driver_for(session):
    """A SessionDriver class bound to one session (Textual makes the driver itself)."""
    return type("SessionDriver", (SessionDriver,), {"session": session})
