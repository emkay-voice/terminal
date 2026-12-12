"""One terminal: the keys in, the screen out.

A Session only reads keystrokes (`feed`) and writes a terminal stream (the
`write` it is given: text with ANSI codes and \\r\\n). So any window can
show it – xterm.js in Emkay, a pseudoterminal in Emkay Code, a real tty with
`emkay-terminal`.
"""
import glob as globmod
import os
import re
import threading
import time

from . import __version__, style
from .commands import REGISTRY, App, Stream, UsageError, load_builtin
from .fs import FS
from .host import Host
from .overlay import Overlay
from . import shell
from .parse import ParseError, Pipeline, Word, parse, tokens
from .text import Texts

HISTORY_KEEP = 500
HISTORY_FILE = os.path.expanduser("~/.local/share/emkay-terminal/history")
#: sourced when the terminal opens, like .bashrc (terminal#17)
RC_FILE = ".emkayrc"

# keys as names
_ESC = {
    "[A": "up", "[B": "down", "[C": "right", "[D": "left", "[H": "home", "[F": "end",
    "OH": "home", "OF": "end", "[1~": "home", "[4~": "end", "[3~": "delete",
    "[5~": "pgup", "[6~": "pgdn", "OA": "up", "OB": "down", "OC": "right", "OD": "left",
    "[1;5C": "word-right", "[1;5D": "word-left",
}
_CTRL = {"\r": "enter", "\n": "enter", "\x7f": "backspace", "\x08": "backspace", "\t": "tab",
         "\x03": "ctrl-c", "\x04": "ctrl-d", "\x0c": "ctrl-l", "\x01": "home", "\x05": "end",
         "\x15": "ctrl-u", "\x0b": "ctrl-k", "\x17": "ctrl-w", "\x02": "ctrl-b", "\x06": "ctrl-f",
         "\x10": "up", "\x0e": "down", "\x13": "ctrl-s", "\x18": "ctrl-x", "\x0f": "ctrl-o",
         "\x07": "ctrl-g", "\x1b": "esc"}


def keys(data: str):
    """The keys in a chunk of input: names ("up", "enter", "ctrl-c") or plain characters."""
    i = 0
    while i < len(data):
        c = data[i]
        if c == "\x1b" and i + 1 < len(data) and data[i + 1] in "[O":
            j = i + 2
            while j < len(data) and not (data[j].isalpha() or data[j] == "~"):
                j += 1
            seq = data[i + 1:j + 1]
            yield _ESC.get(seq, "unknown")
            i = j + 1
            continue
        if c == "\x1b" and i + 1 < len(data) and data[i + 1].isalnum():
            yield "alt-" + data[i + 1].lower()
            i += 2
            continue
        if c == "\r" and data[i + 1:i + 2] == "\n":
            i += 1
        yield _CTRL.get(c, c) if (c in _CTRL or c >= " ") else "unknown"
        i += 1


#: NAME=value as a command
_ASSIGN = re.compile(r"^[A-Za-z_]\w*=")


class _Marker:
    """Where a loop's turn, a function or a script ends in the queue (break, return, exit)."""

    def __init__(self, kind, fn):
        self.kind, self.fn = kind, fn

    def __call__(self):
        self.fn()


class Interrupted(Exception):
    """Ctrl+C while a command was busy (Session.tick)."""


#: what turns while a command is busy
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class Ctx:
    """What a command gets: the session, the files, the host, the words and its input."""

    def __init__(self, session, stdin=None):
        self.session = session
        self.fs = session.fs
        self.host = session.host
        self.t = session.t
        self.env = session.env
        self.stdin = stdin
        #: the output goes straight to the screen (not down a pipe or into a file)
        self.tty = False
        #: an input file couldn't be read (the command says so and returns 1)
        self.failed = False
        self._out = []

    def out(self, text: str):
        self._out.append(text)
        self.session.tick()

    def tick(self):
        """In a long loop: the terminal shows it is busy, and Ctrl+C can stop it."""
        self.session.tick()

    def err(self, text: str):
        self.session.screen(text if text.endswith("\n") else text + "\n")

    def text(self) -> str:
        return "".join(self._out)


class Session:
    def __init__(self, write, host: Host = None, lang: str = None, cols: int = 80, rows: int = 24,
                 overlay: Overlay = None, history_file: str = HISTORY_FILE):
        load_builtin()
        self._write = write
        self._lock = threading.RLock()
        self.host = host or Host(lang)
        self.lang = lang or self.host.lang
        self.t = Texts(self.lang)
        self.overlay = overlay if overlay is not None else Overlay()
        self.fs = FS(self.host, self.overlay)
        self.fs.tick = self.tick       # busy in a folder walk: show it, let Ctrl+C in
        self.cols, self.rows = cols, rows
        self.env = {"HOME": self.fs.home, "USER": "emkay", "SHELL": "emkay-terminal",
                    "TERM": "xterm-256color", "LANG": self.lang, "?": "0"}
        self.history_file = history_file
        self.history = self._load_history()
        self.line, self.pos = "", 0
        self.hist_at = None          # where in the history arrow up/down is
        self.fg = None               # a running Stream or App
        self.functions = {}          # name() { … } (shell.py)
        self._control = None         # break, continue, return, exit on their way
        self._more = ""              # an if/for/while not finished yet: the lines so far
        self._busy = None            # when the command running now began (tick)
        self._interrupt = False      # Ctrl+C came while it was busy
        self._spun = 0               # the spinner's turns (0: not shown)
        self._last_tick = 0.0
        self._typeahead = ""         # keys typed while it was busy, for after
        self.closed = False
        self.on_close = None
        #: colours and columns for output on the screen (off when it goes to a pipe outside)
        self.colour = True
        self._tabbed = False
        self._pending = []           # command lines typed (pasted) while one runs
        self._queue = []             # what is left of the line (and of a script) to run
        self._capturing = 0          # inside capture(): watch, time
        self.rc = True               # run ~/.emkayrc at start (emkay-terminal --norc: no)
        self.aliases = self._load_aliases()

    # -- screen ----------------------------------------------------------------------

    def screen(self, text: str):
        """Write to the terminal; \\n becomes \\r\\n as a terminal wants."""
        with self._lock:
            self._write(text.replace("\r\n", "\n").replace("\n", "\r\n"))

    def raw(self, text: str):
        with self._lock:
            self._write(text)

    def prompt_text(self) -> str:
        if self._more:          # the rest of a for/if/while on its way
            return f"{style.DIM}>{style.OFF} "
        where = self.fs.show(self.fs.cwd)
        return f"{style.OK}emkay@{self.host.name}{style.OFF}:{style.ACCENT}{where}{style.OFF}$ "

    def _prompt_len(self) -> int:
        return len(f"emkay@{self.host.name}:{self.fs.show(self.fs.cwd)}$ ")

    def redraw(self):
        tail = len(self.line) - self.pos
        self.raw("\r\x1b[K" + self.prompt_text() + self.line + (f"\x1b[{tail}D" if tail else ""))

    # -- start and stop -----------------------------------------------------------------

    def start(self):
        """The welcome – Emkay's little face, as in the installer – and the first prompt."""
        t = self.t
        self._system_files(True)
        self.screen(style.banner(t, getattr(self.host, "title", "E M K A Y   T E R M I N A L"), getattr(self.host, "face", True)))
        bits = [self.host.version()]
        if self.host.profile:
            bits.append(t("profile", profile=self.host.profile))
        bits.append(t("lang_is", lang=self.lang))
        self.screen(style.ok(" · ".join(bits)))
        stale = getattr(self.overlay, "stale", None)
        if stale:
            self.screen(style.warn(t("overlay_stale", n=len(stale))))
        import textwrap
        hello = textwrap.wrap(t("hello"), max(30, self.cols - 6))
        self.screen(style.note(hello[0]) + "".join(f"    {line}\n" for line in hello[1:]))
        self.screen(f"  {style.DIM}{t('try')}{style.OFF}\n\n")
        self._profile_scripts()
        # xray: every question from here on, so the last one can be shown (commands/xray.py)
        try:
            from .commands.xray import Recorder
            bus = self.host.bus()
            if bus is not None and getattr(self, "xray", None) is None:
                self.xray = Recorder(bus)
        except Exception:
            pass
        rc = self.fs.home.rstrip("/") + "/" + RC_FILE
        if self.rc and self.fs.exists(rc):
            self.screen(style.note(t("rc_ran", file="~/" + RC_FILE)) + "\n")
            try:
                self.run_script(self.fs.read_text(rc), keep=True)
            except OSError as e:
                self.screen(style.warn(f"~/{RC_FILE}: {e.strerror or e}"))
            return self._next_pipeline()
        self.redraw()

    def _profile_scripts(self):
        """Scripts a profile brought along (terminal#63, emkay#325): named in the welcome,
        never run by themselves. Emkay puts them in ~/scripts with .profile.json beside them:
        {"name": the profile's name, "trusted": from emkay.ai or not, "source": where from}."""
        import json
        t = self.t
        folder = self.fs.home.rstrip("/") + "/scripts"
        try:
            info = json.loads(self.fs.read_text(folder + "/.profile.json"))
            names = sorted(n for n in self.fs.listdir(folder) if n.endswith(".sh"))
        except (OSError, ValueError, AttributeError):
            return
        if not names:
            return
        self.screen(style.note(t("profile_scripts", name=info.get("name") or "?")))
        for n in names:
            self.screen(f"    {style.ACCENT}sh ~/scripts/{n}{style.OFF}\n")
        if not info.get("trusted"):
            self.screen(style.warn(t("profile_scripts_foreign", source=info.get("source") or "?")))
        self.screen("\n")

    def close(self):
        if self.closed:
            return
        self.stop_fg()
        self.closed = True
        self._save_history()
        if self.on_close:
            self.on_close()

    def resize(self, cols: int, rows: int):
        self.cols, self.rows = cols, rows
        if isinstance(self.fg, App):
            self.fg.resize(cols, rows)

    # -- keys ----------------------------------------------------------------------------

    def feed(self, data: str):
        """Keystrokes (or a paste) from the terminal."""
        if self.closed:
            return
        if self._busy is not None and not getattr(self.fg, "raw", False):
            # a command is busy (it let the keys in, tick): Ctrl+C stops it, the rest waits
            if "\x03" in data:
                self._interrupt = True
            self._typeahead += data.replace("\x03", "")
            return
        if getattr(self.fg, "raw", False):   # a Textual app: it reads the sequences itself
            self.fg.data(data)
            return
        for k in keys(data):
            if self.fg is not None:
                if k == "ctrl-c" and isinstance(self.fg, Stream):
                    self.stop_fg()
                    self.screen("^C\n")
                    self._finished(130)
                elif isinstance(self.fg, App):
                    self.fg.key(k)
                elif k == "enter":
                    self._pending.append(self.line)
                    self.line, self.pos = "", 0
                elif len(k) == 1:
                    self.line += k
                continue
            self._key(k)
            if self.closed:
                return

    def _key(self, k: str):
        k = {"ctrl-f": "right", "ctrl-b": "left"}.get(k, k)   # emacs keys, as bash has them
        tab = k == "tab"
        if k == "enter":
            line = self.line
            self.line, self.pos, self.hist_at = "", 0, None
            self.screen("\n")
            self.run_line(line)
        elif k == "backspace":
            if self.pos:
                self.line = self.line[:self.pos - 1] + self.line[self.pos:]
                self.pos -= 1
                self.redraw()
        elif k == "delete":
            if self.pos < len(self.line):
                self.line = self.line[:self.pos] + self.line[self.pos + 1:]
                self.redraw()
        elif k == "left":
            if self.pos:
                self.pos -= 1
                self.raw("\x1b[D")
        elif k == "right":
            if self.pos < len(self.line):
                self.pos += 1
                self.raw("\x1b[C")
        elif k == "home":
            self.pos = 0
            self.redraw()
        elif k == "end":
            self.pos = len(self.line)
            self.redraw()
        elif k == "word-left":
            p = self.pos
            while p and self.line[p - 1] == " ":
                p -= 1
            while p and self.line[p - 1] != " ":
                p -= 1
            self.pos = p
            self.redraw()
        elif k == "word-right":
            p, n = self.pos, len(self.line)
            while p < n and self.line[p] == " ":
                p += 1
            while p < n and self.line[p] != " ":
                p += 1
            self.pos = p
            self.redraw()
        elif k in ("up", "down"):
            self._history_step(-1 if k == "up" else 1)
        elif k == "ctrl-c":
            self.screen("^C\n")
            self.line, self.pos, self.hist_at = "", 0, None
            self.env["?"] = "130"
            self.redraw()
        elif k == "ctrl-d":
            if not self.line:
                self.screen("\n")
                self.close()
        elif k == "ctrl-l":
            self.raw("\x1b[H\x1b[2J")
            self.redraw()
        elif k == "ctrl-u":
            self.line, self.pos = self.line[self.pos:], 0
            self.redraw()
        elif k == "ctrl-k":
            self.line = self.line[:self.pos]
            self.redraw()
        elif k == "ctrl-w":
            p = self.pos
            while p and self.line[p - 1] == " ":
                p -= 1
            while p and self.line[p - 1] != " ":
                p -= 1
            self.line, self.pos = self.line[:p] + self.line[self.pos:], p
            self.redraw()
        elif tab:
            self._complete()
        elif len(k) == 1:
            self.line = self.line[:self.pos] + k + self.line[self.pos:]
            self.pos += 1
            if self.pos == len(self.line):
                self.raw(k)
            else:
                self.redraw()
        self._tabbed = tab

    def _history_step(self, step: int):
        if not self.history:
            return
        if self.hist_at is None:
            if step > 0:
                return
            self._draft = self.line
            self.hist_at = len(self.history)
        self.hist_at = max(0, min(len(self.history), self.hist_at + step))
        self.line = self.history[self.hist_at] if self.hist_at < len(self.history) else self._draft
        self.pos = len(self.line)
        self.redraw()

    # -- completion ---------------------------------------------------------------------

    def _complete(self):
        before = self.line[:self.pos]
        word_start = before.rfind(" ") + 1
        word = before[word_start:]
        first = not before[:word_start].strip() or before[:word_start].rstrip().endswith(("|", ";", "&&", "||"))
        cmd = None
        if not first:
            segment = before[:word_start]
            for sep in ("||", "|", ";", "&&"):
                segment = segment.rsplit(sep, 1)[-1]
            words = segment.split()
            cmd = REGISTRY.get(words[0]) if words else None
        found = None
        if cmd is not None and cmd.complete:
            try:
                found = cmd.complete(self, words[1:], word)
            except Exception:              # Tab must never break the line
                found = None
        if first and "/" not in word:
            # the terminal's commands, your aliases and functions, and installed programs (ovos-tui)
            names = set(REGISTRY) | set(self.aliases) | set(self.functions)
            try:
                from . import programs
                names |= set(programs.scripts())
            except Exception:
                pass
            options = sorted(n for n in names if n.startswith(word))
            done = [o + " " for o in options]
        elif found is not None:
            done = [f if f.endswith("/") else f + " " for f in found]
        else:
            folder, sep, part = word.rpartition("/")
            vfolder = self.fs.abs(folder or "/") if sep else self.fs.cwd
            prefix = folder + "/" if sep else ""
            try:
                names = self.fs.listdir(vfolder)
            except OSError:
                names = []
            options = sorted(n for n in names if n.startswith(part) and (part.startswith(".") or not n.startswith(".")))
            done = [prefix + o + ("/" if self.fs.isdir(vfolder.rstrip("/") + "/" + o) else " ") for o in options]
        if not done:
            return
        common = done[0]
        for d in done[1:]:
            while not d.startswith(common):
                common = common[:-1]
        if len(common) > len(word):
            self.line = self.line[:word_start] + common + self.line[self.pos:]
            self.pos = word_start + len(common)
            self.redraw()
        elif len(done) > 1 and self._tabbed:
            self.screen("\n" + _columns([d.rstrip(" ").rsplit("/", 1)[-1] or d for d in done], self.cols) + "\n")
            self.redraw()

    # -- running --------------------------------------------------------------------------

    def run_line(self, line: str):
        if line.strip():
            if not self.history or self.history[-1] != line:
                self.history.append(line)
                self.history = self.history[-HISTORY_KEEP:]
                self._save_history()
        try:
            nodes = shell.read(self._more + line)
        except shell.Incomplete:
            self._more += line + "\n"          # for …; do – the rest comes on the next lines
            return self._after_command()
        except (shell.ShellError, ParseError) as e:
            self._more = ""
            self.screen(self.t("parse_error", near=str(e)) + "\n")
            self.env["?"] = "2"
            return self._after_command()
        self._more = ""
        if shell.plain(nodes):                 # simple commands: as a line always ran
            try:
                self._queue = list(parse(";".join(n.text for n in nodes), self.env, self._sub))
            except ParseError as e:
                self.screen(self.t("parse_error", near=str(e)) + "\n")
                self.env["?"] = "2"
                self._queue = []
        else:
            self._queue = self._compile(nodes)
        self._next_pipeline()

    # The queue holds what is left to run: Pipelines from the line typed, and from a
    # script also its lines (parsed when their turn comes, so `export` on one line is
    # seen on the next) and a callable that puts things back when the script ends.

    def _next_pipeline(self):
        while self._queue:
            p = self._queue.pop(0)
            if callable(p):
                p()
                continue
            if isinstance(p, str):
                try:
                    self._queue[0:0] = parse(p, self.env, self._sub)
                except ParseError as e:
                    self.screen(self.t("parse_error", near=str(e)) + "\n")
                    self.env["?"] = "2"
                continue
            result = self._run_pipeline(p)
            if isinstance(result, (Stream, App)):
                self._then = p.then
                return
            self.env["?"] = str(result)
            self._skip_after(p.then, result)
            if self._control:
                self._unwind()
        self._after_command()

    def _skip_line(self):
        """a && b: a failed, so the rest of this line is skipped – not the rest of a script."""
        while self._queue and isinstance(self._queue[0], Pipeline):
            self._queue.pop(0)

    def _skip_after(self, then, status):
        """a && b fails: b is skipped; a || b succeeds: b is skipped – and what follows b
        by its own && or || is decided the same way (a && b || c)."""
        skip = (then == "&&" and status != 0) or (then == "||" and status == 0)
        while skip and self._queue and isinstance(self._queue[0], Pipeline):
            q = self._queue.pop(0)
            skip = (q.then == "&&" and status != 0) or (q.then == "||" and status == 0)

    # -- shell structures (shell.py, terminal#52) -----------------------------------------

    def _sub(self, text):
        """$( … ) and `…`: what the command writes, without its last newlines."""
        return self.capture(text).rstrip("\n")

    def _compile(self, nodes) -> list:
        out = []
        for n in nodes:
            if isinstance(n, shell.Cmd):
                out.append(n.text)
            elif isinstance(n, shell.Func):
                out.append(lambda n=n: self.functions.__setitem__(n.name, n.body))
            elif isinstance(n, shell.If):
                out += self._if(n.branches, n.otherwise)
            elif isinstance(n, shell.Loop):
                out += self._loop(n, 0)
            elif isinstance(n, shell.For):
                out.append(lambda n=n: self._for(n))
            elif isinstance(n, shell.Case):
                out.append(lambda n=n: self._case(n))
        return out

    def _if(self, branches, otherwise):
        cond, body = branches[0]

        def decide():
            if self.env.get("?") == "0":
                self._queue[0:0] = self._compile(body)
            elif branches[1:]:
                self._queue[0:0] = self._if(branches[1:], otherwise)
            elif otherwise:
                self._queue[0:0] = self._compile(otherwise)
            else:
                self.env["?"] = "0"
        return [cond, decide]

    def _loop(self, n, turns):
        def check():
            if (self.env.get("?") == "0") == n.until:
                self.env["?"] = "0"
                return
            if turns >= shell.MAX_TURNS:
                self.screen(self.t("shell.endless", n=shell.MAX_TURNS) + "\n")
                self.env["?"] = "1"
                return
            again = _Marker("loop", lambda: self._queue.__setitem__(slice(0, 0), self._loop(n, turns + 1)))
            self._queue[0:0] = self._compile(n.body) + [again]
        return [n.cond, check]

    def _words(self, text):
        return self._expand([w for w in tokens(text, self.env, self._sub) if isinstance(w, Word)])

    def _for(self, n):
        try:
            if n.words is None or n.words.strip() in ('"$@"', "$@", '"${@}"', "${@}"):    # each argument
                words = [self.env[str(i)] for i in range(1, int(self.env.get("#", "0") or 0) + 1) if str(i) in self.env]
            else:
                words = self._words(n.words)
        except ParseError as e:
            self.screen(self.t("parse_error", near=str(e)) + "\n")
            self.env["?"] = "2"
            return
        if not words:
            self.env["?"] = "0"

        def turn(i):
            if i >= len(words) or i >= shell.MAX_TURNS:
                return
            self.env[n.var] = words[i]
            self._queue[0:0] = self._compile(n.body) + [_Marker("loop", lambda: turn(i + 1))]
        turn(0)

    def _case(self, n):
        try:
            word = " ".join(w.text for w in tokens(n.word, self.env, self._sub) if isinstance(w, Word))
            for pats, body in n.arms:
                pats = [" ".join(w.text for w in tokens(pt, self.env, self._sub) if isinstance(w, Word)) or pt
                        for pt in pats]
                if shell.matches(word, pats):
                    self._queue[0:0] = self._compile(body)
                    return
        except ParseError as e:
            self.screen(self.t("parse_error", near=str(e)) + "\n")
            self.env["?"] = "2"
            return
        self.env["?"] = "0"

    def control(self, kind, status=0):
        """break, continue, return, exit in a script: the queue is taken away up to where
        they belong (a loop's end, a function's or a script's)."""
        self._control = (kind, status)

    def in_script(self) -> bool:
        return any(isinstance(q, _Marker) and q.kind == "script" for q in self._queue or [])

    def _unwind(self):
        kind, n = self._control
        self._control = None
        want = {"break": ("loop",), "continue": ("loop",), "return": ("func", "script"), "exit": ("script",)}[kind]
        count = n if kind in ("break", "continue") else 1
        while self._queue:
            q = self._queue.pop(0)
            if isinstance(q, _Marker) and q.kind in want:
                count -= 1
                if count > 0:
                    continue
                if kind in ("return", "exit"):
                    self.env["?"] = str(n)
                if kind != "break":
                    q()
                return

    def run_script(self, text: str, args=(), keep: bool = False):
        """Run a script's lines after the current command: `source` (keep=True) runs
        them here, `sh` in a copy – cd, export and alias in it don't stay. $1 … $@
        are the arguments. Inside watch or time (capture) it runs at once and gives
        back what it wrote."""
        saved = (dict(self.env), self.fs.cwd, dict(self.aliases))
        for k in [k for k in self.env if k.isdigit() or k in ("@", "#")]:
            del self.env[k]
        self.env.update({str(i): a for i, a in enumerate(args, 1)})
        self.env["@"], self.env["#"] = " ".join(args), str(len(args))

        def done():
            env, cwd, aliases = saved
            if keep:
                for k in [k for k in self.env if k.isdigit() or k in ("@", "#")]:
                    del self.env[k]
                self.env.update({k: v for k, v in env.items() if k.isdigit() or k in ("@", "#")})
            else:
                status = self.env.get("?", "0")
                self.env.clear()
                self.env.update(env)
                self.env["?"] = status
                self.fs.cwd = cwd
                self.aliases.clear()
                self.aliases.update(aliases)

        try:
            nodes = shell.read(text)
        except (shell.ShellError, ParseError) as e:
            done()
            self.screen(self.t("parse_error", near=str(e)) + "\n")
            self.env["?"] = "2"
            return None
        self._queue[0:0] = self._compile(nodes) + [_Marker("script", done)]
        return None

    def _after_command(self):
        if self.closed:
            return
        self.fg = None
        if getattr(self, "_queue", None):
            return self._next_pipeline()
        if self._pending:
            line = self._pending.pop(0)
            self.redraw_line(line)
            return self.run_line(line)
        self.redraw()
        if self._typeahead:
            data, self._typeahead = self._typeahead, ""
            self.feed(data)

    def redraw_line(self, line):
        self.raw("\r\x1b[K" + self.prompt_text() + line)
        self.screen("\n")

    def app_done(self, status: int = 0):
        """An App is finished (it has put the screen back)."""
        self._finished(status)

    def stream_done(self, status: int = 0):
        """A Stream ended by itself (the file or the bus went away)."""
        if self.fg is not None:
            self.fg = None
            self._finished(status)

    def _finished(self, status: int):
        self.fg = None
        self.env["?"] = str(status)
        self._skip_after(getattr(self, "_then", ";"), status)
        if self._control:
            self._unwind()
        self._after_command()

    def stop_fg(self):
        fg, self.fg = self.fg, None
        if isinstance(fg, Stream):
            try:
                fg.stop()
            except Exception:
                pass

    def _expand(self, words) -> list:
        out = []
        for w in words:
            text = w.text
            if w.tilde:
                text = self.fs.home + text[1:] if (text == "~" or text.startswith("~/")) else text
            if w.glob:
                found = self._glob(text)
                if found:
                    out.extend(found)
                    continue
            out.append(text)
        return out

    def _glob(self, pattern: str) -> list:
        vpat = self.fs.abs(pattern)
        real = self.fs.real(os.path.dirname(vpat)) if os.path.dirname(vpat) else None
        if not real:
            return []
        hits = sorted(globmod.glob(os.path.join(real, os.path.basename(vpat))))
        shown_dir = os.path.dirname(pattern)
        return [os.path.join(shown_dir, os.path.basename(h)) if shown_dir else os.path.basename(h) for h in hits]

    def _run_pipeline(self, p):
        stdin = None
        for n, words in enumerate(p.stages):
            args = self._expand(words)
            last = n == len(p.stages) - 1
            ctx = Ctx(self, stdin)
            ctx.tty = last and p.out is None and self.colour
            result = self._call(ctx, args)
            if isinstance(result, Stream):
                return self._stream(result, p.stages[n + 1:], p)
            if isinstance(result, App):
                if not last:
                    return 1
                self.fg = result
                result.start(self)
                return result
            stdin = ctx.text()
            status = result or 0
        return self._deliver(stdin, p, status)

    def _deliver(self, text, p, status=0):
        if p.out is not None:
            target = self._expand([p.out])[0]
            try:
                self.fs.write_text(target, text, append=p.append)
            except OSError as e:
                self.screen(self.t("cant_write", path=target, why=e.strerror or str(e)) + "\n")
                return 1
        elif text:
            self.screen(text)
        return status

    def _stream(self, stream, after, p):
        """Run a Stream; what it emits goes through the rest of the pipe, chunk by chunk."""
        def emit(text):
            for words in after:
                ctx = Ctx(self, text)
                self._call(ctx, self._expand(words))
                text = ctx.text()
            if text:
                self._deliver(text, p)
        self.fg = stream
        stream.start(emit)
        return stream

    def _system_files(self, first=False):
        """/etc and /proc where the machine has none (Emkay; sysfiles.py, terminal#52)."""
        try:
            from . import sysfiles
            if first:
                sysfiles.write_static(self.host)
            sysfiles.refresh(self.host)
        except Exception:
            pass   # never a reason for a command not to run

    def _call(self, ctx, args):
        while args and _ASSIGN.match(args[0]):       # x=1 (and local x=1)
            k, _, v = args[0].partition("=")
            self.env[k] = v
            args = args[1:]
        if not args:
            return 0
        self._system_files()
        fn = self.functions.get(args[0])
        if fn is not None:
            return self._call_function(fn, args[1:])
        if "/" in args[0] and args[0] not in REGISTRY:          # ./script.sh
            return self._run_file(ctx, args)
        if args[0] in self.aliases:                  # alias ll='ls -l'
            import shlex
            try:
                args = shlex.split(self.aliases[args[0]]) + args[1:]
            except ValueError:
                pass
        name, rest = args[0], args[1:]
        cmd = REGISTRY.get(name)
        if not cmd:
            from . import programs                  # an installed program: pip install ovos-tui-client
            ep = programs.find(name)
            if ep is not None:
                return programs.run(ctx, name, ep, rest)
            ctx.err(self.t("not_found", cmd=name))
            # a sentence, not a command: perhaps it was meant for the assistant
            hint = f'ovos-say-to "{" ".join(args)}"' if len(args) > 1 and "ovos-say-to" in REGISTRY else None
            if hint:
                ctx.err(self.t("did_you_mean", hint=hint))
            return 127
        if "--help" in rest or (rest == ["-h"] and not cmd.h_flag):    # ls --help, sort -h
            from .commands.core import short_help
            return short_help(ctx, name)
        outer = self._busy is None
        if outer:
            self._busy = time.monotonic()
        try:
            return cmd.fn(ctx, rest)
        except Interrupted:
            ctx._out = []
            ctx.err("^C")
            return 130
        except UsageError as e:
            ctx.err(self.t("bad_option", cmd=name, opt=str(e)))
            ctx.err(self.t("usage", usage=cmd.usage))
            ctx.err(self.t("help_hint", cmd=name))
            return 2
        except Exception as e:   # a command must never take the terminal down
            ctx.err(f"{name}: {type(e).__name__}: {e}")
            return 1
        finally:
            if outer:
                self._busy = None
                self._interrupt = False
                if self._spun:
                    self.raw("\r\x1b[K")
                    self._spun = 0

    def tick(self):
        """Called often by commands at work (Ctx.out, Ctx.tick, the file walks). Every
        tenth of a second: after a moment a spinner shows it is busy, and the Host lets
        keys in (Emkay: one thread, so it lets the page's messages through; a real
        machine: the tty is looked at). Ctrl+C among them stops the command."""
        if self._busy is None:
            return
        now = time.monotonic()
        if now - self._last_tick < 0.1:
            return
        self._last_tick = now
        if now - self._busy > 0.4 and self.colour and not self._capturing:
            self.raw(f"\r{SPIN[self._spun % len(SPIN)]} ")
            self._spun += 1
        pause = getattr(self.host, "pause", None)
        data = None
        if pause is not None:
            try:
                data = pause()
            except Exception:
                data = None
        if data:
            self.feed(data)
        if self._interrupt:
            self._interrupt = False
            raise Interrupted()

    def _call_function(self, body, args):
        keep = {"@": "", "#": "0"}
        keep.update({k: v for k, v in self.env.items() if k.isdigit() or k in ("@", "#")})
        for k in [k for k in self.env if k.isdigit() or k in ("@", "#")]:
            del self.env[k]
        self.env.update({str(i): a for i, a in enumerate(args, 1)})
        self.env["@"], self.env["#"] = " ".join(args), str(len(args))

        def back():
            for k in [k for k in self.env if k.isdigit() or k in ("@", "#")]:
                del self.env[k]
            self.env.update(keep)
        self._queue[0:0] = self._compile(body) + [_Marker("func", back)]
        return 0

    def _run_file(self, ctx, args):
        """./script.sh: a file that may be run (chmod +x) – sh, or python by its #! line."""
        real = self.fs.real(args[0])
        if not real or not os.path.isfile(real):
            ctx.err(self.t("not_found", cmd=args[0]))
            return 127
        if not os.access(real, os.X_OK):
            ctx.err(self.t("shell.not_runnable", path=args[0]))
            return 126
        text = self.fs.read_text(args[0])
        first = text.split("\n", 1)[0]
        if first.startswith("#!") and "python" in first:
            return self._call(ctx, ["python", args[0]] + list(args[1:]))
        out = self.run_script(text, args[1:])
        if out:
            ctx.out(out)
        return 0

    def capture(self, line: str) -> str:
        """Run a line and give back what it writes ($( … ), watch, time): the same way a
        line typed runs – functions, loops and scripts too – with no prompt, and
        nothing that keeps running (a Stream or an App in it is left out)."""
        try:
            nodes = shell.read(line)
            items = self._compile(nodes) if not shell.plain(nodes) else \
                list(parse(";".join(n.text for n in nodes), self.env, self._sub))
        except (shell.ShellError, ParseError) as e:
            return self.t("parse_error", near=str(e)) + "\n"
        out = []
        kept = (self._queue, self.screen, self.raw, self.fg, self._after_command, self.colour,
                getattr(self, "_then", ";"))
        self._queue = items
        self.screen = self.raw = out.append
        self._after_command = lambda: None
        self.colour = False
        self.fg = None
        self._capturing += 1
        try:
            self._next_pipeline()
            fg = self.fg
            if isinstance(fg, Stream):
                try:
                    fg.stop()
                except Exception:
                    pass
        finally:
            self._capturing -= 1
            (self._queue, self.screen, self.raw, self.fg, self._after_command, self.colour,
             self._then) = kept
        self.captured_status = int(self.env.get("?", "0") or 0)
        return "".join(out)

    # -- aliases -----------------------------------------------------------------------

    @property
    def _aliases_file(self):
        return os.path.join(os.path.dirname(self.history_file), "aliases.json") if self.history_file else None

    def _load_aliases(self):
        import json
        if not self._aliases_file:
            return {}
        try:
            with open(self._aliases_file, encoding="utf-8") as f:
                return dict(json.load(f))
        except (OSError, ValueError):
            return {}

    def save_aliases(self):
        import json
        if not self._aliases_file:
            return
        try:
            os.makedirs(os.path.dirname(self._aliases_file), exist_ok=True)
            with open(self._aliases_file, "w", encoding="utf-8") as f:
                json.dump(self.aliases, f, indent=1)
        except OSError:
            pass

    # -- history -------------------------------------------------------------------------

    def _load_history(self):
        if not self.history_file:
            return []
        try:
            with open(self.history_file, encoding="utf-8") as f:
                return [l.rstrip("\n") for l in f if l.strip()][-HISTORY_KEEP:]
        except OSError:
            return []

    def _save_history(self):
        if not self.history_file:
            return
        try:
            os.makedirs(os.path.dirname(self.history_file), exist_ok=True)
            with open(self.history_file, "w", encoding="utf-8") as f:
                f.write("\n".join(self.history) + "\n")
        except OSError:
            pass


def _columns(items, width) -> str:
    if not items:
        return ""
    w = max(len(i) for i in items) + 2
    per = max(1, width // w)
    rows = []
    for i in range(0, len(items), per):
        rows.append("".join(x.ljust(w) for x in items[i:i + per]).rstrip())
    return "\n".join(rows)


__all__ = ["Session", "keys", "Ctx", "__version__"]
