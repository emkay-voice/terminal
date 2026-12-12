"""Installed programs as commands, in-process as in Emkay, and Textual apps (terminal#49)."""
import asyncio
import re
import sys
import types

import pytest

from emkay_terminal import Session, programs
from emkay_terminal.host import Host

ANSI = re.compile(r"\x1b\[[0-9;?<>]*[A-Za-z]")


class _Bus:
    """A bus as Emkay's in-process one: emit/on/close, no websocket."""

    def __init__(self):
        self.sent, self.closed = [], False

    def emit(self, msg):
        self.sent.append(msg)

    def close(self):
        self.closed = True


class InProcessHost(Host):
    """Emkay's way: no programs to start, the bus is in this process."""
    name = "test"

    def __init__(self):
        super().__init__("en")
        self.raw_bus = _Bus()

    def skill_dirs(self):
        return {}

    def run_program(self, ctx, name, ep, args):
        return None

    def bus_client(self):
        return self.raw_bus


class _EP:
    def __init__(self, fn, name="prog"):
        self.fn, self.name, self.module, self.attr = fn, name, "x", "y"

    def load(self):
        return self.fn


@pytest.fixture
def term(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    screen = []
    s = Session(screen.append, host=InProcessHost(), lang="en", history_file=str(tmp_path / "hist"))
    s.screen_log = screen
    found = {}
    monkeypatch.setattr(programs, "find", lambda name: found.get(name))
    s.programs = found

    def run(line):
        screen.clear()
        s.feed(line + "\r")
        return ANSI.sub("", "".join(screen)).replace("\r\n", "\n")
    s.run = run
    return s


def test_a_program_prints_gets_its_arguments_and_exits(term):
    def prog():
        print("args:", sys.argv[1:])
        sys.exit(3)
    term.programs["prog"] = _EP(prog)
    assert "args: ['one', 'two']" in term.run("prog one two")
    assert "status 3" in term.run("echo status $?")


def test_an_unknown_command_is_still_unknown(term):
    assert "not found" in term.run("no-such-prog").lower()


def test_a_program_failing_shows_why_and_the_terminal_goes_on(term):
    def prog():
        raise ValueError("broken")
    term.programs["prog"] = _EP(prog)
    out = term.run("prog; echo still here")
    assert "ValueError: broken" in out and "still here" in out


def test_a_program_gets_the_hosts_bus(term, monkeypatch):
    class Real:
        def __init__(self, *a, **k):
            raise AssertionError("a websocket")
    fake = types.ModuleType("ovos_bus_client")
    fake.MessageBusClient = Real
    monkeypatch.setitem(sys.modules, "ovos_bus_client", fake)
    got = {}

    def prog():
        from ovos_bus_client import MessageBusClient
        client = MessageBusClient(host="127.0.0.1", port=8181)
        client.run_in_thread()
        client.emit("hello")
        client.close()                  # the OVOS the terminal is in goes on
        got["client"] = client
    term.programs["prog"] = _EP(prog)
    term.run("prog")
    assert term.host.raw_bus.sent == ["hello"] and not term.host.raw_bus.closed
    assert fake.MessageBusClient is Real          # put back afterwards


def test_a_textual_app_runs_full_screen_and_quits():
    pytest.importorskip("textual")
    from textual.app import App as TApp
    from textual.widgets import Static

    class Hello(TApp):
        BINDINGS = [("q", "quit_with_code", "Quit")]

        def compose(self):
            yield Static("…")

        def action_quit_with_code(self):
            self.exit(return_code=4)

        def on_mount(self):
            # Emkay: a thread worker's body runs on the app's own thread
            self.call_from_thread(self.query_one(Static).update, "Hello from Textual")

    def prog():
        Hello().run()
        raise AssertionError("run() hands the app to the session")

    async def main():
        screen = []
        s = Session(screen.append, host=InProcessHost(), lang="en", history_file=None, cols=60, rows=12)
        s.start()
        found = {"hello": _EP(prog, "hello")}
        saved = programs.find
        programs.find = lambda name: found.get(name)
        try:
            s.feed("hello\r")
            assert getattr(s.fg, "raw", False)              # the app has the keys
            for _ in range(100):
                await asyncio.sleep(0.05)
                if "Hello from Textual" in "".join(screen):
                    break
            assert "Hello from Textual" in "".join(screen)
            s.resize(70, 14)
            s.feed("q")
            for _ in range(100):
                await asyncio.sleep(0.05)
                if s.fg is None:
                    break
            assert s.fg is None and s.env.get("?") == "4"   # back at the prompt, its exit code
            assert "\x1b[?1049l" in "".join(screen)          # off the alternate screen
        finally:
            programs.find = saved

    asyncio.run(main())


def test_tab_finds_installed_programs(term, monkeypatch):
    monkeypatch.setattr(programs, "scripts", lambda: {"ovos-tui": _EP(lambda: 0, "ovos-tui")})
    term.feed("ovos-t\t")
    assert term.line == "ovos-tui "


def test_long_work_shows_it_works_and_ctrl_c_stops_it(monkeypatch):
    from emkay_terminal.commands import REGISTRY, Steps, command
    done = []

    @command("slow-test", group="system")
    def slow(ctx, args):
        def steps():
            for i in range(10000):
                done.append(i)
                yield f"{i}\n" if i % 1000 == 0 else None
        return Steps(ctx, steps())
    monkeypatch.setattr(Steps, "SHOW_AFTER", 0)

    async def main():
        screen = []
        s = Session(screen.append, host=InProcessHost(), lang="en", history_file=None)
        s.start()
        s.feed("slow-test\r")
        for _ in range(30):
            await asyncio.sleep(0)
        assert s.fg is not None and 0 < len(done) < 10000      # going, and the loop got turns
        assert any(c in "".join(screen) for c in Steps.SPIN)     # it shows it is working
        s.feed("\x03")
        n = len(done)
        for _ in range(30):
            await asyncio.sleep(0)
        assert s.fg is None and len(done) == n and s.env["?"] == "130"
    try:
        asyncio.run(main())
    finally:
        REGISTRY.pop("slow-test", None)


def test_a_busy_command_stops_on_ctrl_c_and_keys_typed_meanwhile_come_after(term, monkeypatch):
    from emkay_terminal import session as sessmod
    from emkay_terminal.commands import REGISTRY, command
    clock = [0.0]

    def tick_clock():
        clock[0] += 0.2
        return clock[0]
    monkeypatch.setattr(sessmod.time, "monotonic", tick_clock)
    calls = [0]

    def pause():
        calls[0] += 1
        return "echo after\r\x03" if calls[0] == 3 else None
    term.host.pause = pause
    term.colour = True
    turns = [0]

    @command("busy-test", group="system")
    def busy(ctx, args):
        for _ in range(100000):
            turns[0] += 1
            ctx.tick()
        return 0
    try:
        out = term.run("busy-test")
        assert "^C" in out and turns[0] < 100000            # stopped where it was
        assert any(c in "".join(term.screen_log) for c in sessmod.SPIN) or "after" in out
        assert "after" in out                               # what was typed ran after
        assert term.env["?"] == "0" and term._busy is None
    finally:
        REGISTRY.pop("busy-test", None)
