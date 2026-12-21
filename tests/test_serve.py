"""The terminal over the bus (serve.py, emkay-home#111): a real one, in a pseudoterminal."""
import json
import sys
import time

import pytest

from emkay_terminal import serve
from emkay_terminal.host import Bus, Host

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="no pseudoterminals")


class Message:
    def __init__(self, msg_type, data=None, context=None):
        self.msg_type, self.data, self.context = msg_type, data or {}, context or {}

    def response(self, data):
        return Message(self.msg_type + ".response", data)

    def serialize(self):
        return json.dumps({"type": self.msg_type, "data": self.data, "context": self.context})


class FakeBus:
    def __init__(self):
        self.handlers, self.sent = {}, []

    def on(self, name, fn):
        self.handlers.setdefault(name, []).append(fn)

    def remove(self, name, fn):
        self.handlers[name].remove(fn)

    def emit(self, m):
        self.sent.append(m)
        for fn in self.handlers.get(m.msg_type, []) + self.handlers.get("message", []):
            fn(m)

    def ask(self, name, **data):
        self.emit(Message(serve.PREFIX + name, data))

    def screen(self, sid):
        out = {m.data["n"]: m.data["data"] for m in self.sent
               if m.msg_type == serve.PREFIX + "output" and m.data["sid"] == sid}
        return "".join(out[n] for n in sorted(out))

    def types(self):
        return [m.msg_type for m in self.sent]


def until(fn, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def bus(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    b = FakeBus()
    b.terminals = serve.Terminals(b, Message, {"EMKAY_TERMINAL_NAME": "home"})
    yield b
    b.terminals.close()


def test_a_terminal_over_the_bus(bus, tmp_path):
    bus.ask("open", sid="a", cols=100, rows=30, lang="en")
    assert any(m.msg_type == serve.PREFIX + "open.response" and m.data == {"ok": True} for m in bus.sent)
    assert until(lambda: "emkay@home" in bus.screen("a")), bus.screen("a")
    # the keys overtake each other on the bus, and are put right
    for n, k in reversed(list(enumerate("echo over-the-bus > f.txt\r"))):
        bus.ask("input", sid="a", n=n, data=k)
    assert until(lambda: (tmp_path / "f.txt").exists() and (tmp_path / "f.txt").read_text() == "over-the-bus\n"), \
        bus.screen("a")


def test_an_installed_program_has_the_size_of_the_page(bus):
    bus.ask("open", sid="a", cols=101, rows=33)
    assert until(lambda: "emkay@home" in bus.screen("a"))
    w = bus.terminals.windows["a"]
    import fcntl
    import struct
    import termios
    size = struct.unpack("HHHH", fcntl.ioctl(w.fd, termios.TIOCGWINSZ, b"\0" * 8))
    assert size[:2] == (33, 101)
    bus.ask("resize", sid="a", cols=60, rows=20)
    size = struct.unpack("HHHH", fcntl.ioctl(w.fd, termios.TIOCGWINSZ, b"\0" * 8))
    assert size[:2] == (20, 60)


def test_exit_closes_it(bus):
    bus.ask("open", sid="a")
    assert until(lambda: "emkay@home" in bus.screen("a"))
    bus.ask("input", sid="a", n=0, data="exit\r")
    assert until(lambda: serve.PREFIX + "closed" in bus.types())
    assert not bus.terminals.windows


def test_nobody_looking_closes_it(bus, monkeypatch):
    bus.ask("open", sid="a")
    proc = bus.terminals.windows["a"].proc
    bus.terminals.sweep()
    assert "a" in bus.terminals.windows
    bus.terminals.windows["a"].seen -= serve.LEASE + 1
    bus.terminals.sweep()
    assert not bus.terminals.windows and proc.poll() is not None


def test_not_more_than_a_few_and_not_twice(bus, monkeypatch):
    monkeypatch.setattr(serve, "MOST", 1)
    bus.ask("open", sid="a")
    bus.ask("open", sid="a")
    bus.ask("open", sid="b")
    answers = [m.data for m in bus.sent if m.msg_type.endswith("open.response")]
    assert answers == [{"ok": True}, {"error": "sid"}, {"error": "many"}]


def test_ordered():
    out = []
    o = serve.Ordered(out.append)
    for n in (2, 0, 1, 1, 4, 3):
        o.put(n, n)
    assert out == [0, 1, 2, 3, 4]
    o.most = 3
    for n in (9, 7, 8, 10):          # 5 and 6 never came
        o.put(n, n)
    assert out == [0, 1, 2, 3, 4, 7, 8, 9, 10]


def test_until(tmp_path):
    f = tmp_path / "until"
    assert not serve.allowed(f)
    f.write_text("nonsense")
    assert not serve.allowed(f)
    f.write_text(str(time.time() + 60))
    assert serve.allowed(f)
    f.write_text(str(time.time() - 1))
    assert not serve.allowed(f)
    assert serve.main(["--until", str(f)]) == 0      # past: it ends at once, and tidies up
    assert not f.exists()


def test_the_terminal_does_not_show_itself():
    """`bus watch` in a terminal over the bus would show its own screen for ever."""
    b, heard = FakeBus(), []
    Bus(b, Message).listen(heard.append)
    b.emit(Message(serve.PREFIX + "output", {"sid": "a", "n": 0, "data": "x"}))
    b.emit(Message("speak", {"utterance": "hello"}))
    assert [m["type"] for m in heard] == ["speak"]


def test_reboot_asks_whoever_runs_it(monkeypatch):
    b = FakeBus()
    host = Host("en")
    host._bus = Bus(b, Message)
    monkeypatch.setenv("EMKAY_TERMINAL_RESTART", "ovos.emkay_home.restart")
    assert host.restart() is True
    assert b.types() == ["ovos.emkay_home.restart"]
