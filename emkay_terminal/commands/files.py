"""Files and text: ls cat less head tail grep find wc diff cp mv rm mkdir touch."""
import difflib
import fnmatch
import os
import re
import stat as st
import time

from .. import style
from . import App, Stream, UsageError, command, options


# -- helpers -----------------------------------------------------------------------

def _inputs(ctx, cmd, paths):
    """(name, text) for each path – or the piped input when there are none. Errors are said."""
    if not paths:
        yield None, ctx.stdin or ""
        return
    for p in paths:
        if p == "-":
            yield None, ctx.stdin or ""
            continue
        if not ctx.fs.exists(p):
            ctx.err(ctx.t("no_such", cmd=cmd, path=p))
            ctx.failed = True
            continue
        if ctx.fs.isdir(p):
            ctx.err(ctx.t("is_dir", cmd=cmd, path=p))
            ctx.failed = True
            continue
        try:
            yield p, ctx.fs.read_text(p)
        except OSError as e:
            ctx.err(f"{cmd}: {p}: {e.strerror}")
            ctx.failed = True


def _human(n: int) -> str:
    for unit in ("", "K", "M", "G"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "" or n >= 10 else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}T"


def _packaged(ctx, cmd, path) -> bool:
    """A file of an installed package may be edited (the overlay keeps it), not moved or removed."""
    own = ctx.fs.owner(path)
    if own:
        ctx.err(ctx.t("packaged", cmd=cmd, path=path, pkg=own[0]))
        return True
    return False


def _is_home_link(fs, vpath):
    """~/.config and ~/.local when they are links: Emkay started from a profile keeps them
    somewhere of its own. They are the home folder's all the same (terminal#76)."""
    return vpath in (fs.home + "/.config", fs.home + "/.local")


def _walk(fs, vpath):
    """Every path below a folder (virtual paths), folders first, without following loops."""
    seen = set()

    def go(v):
        real = fs.real(v)
        key = os.path.realpath(real) if real else v
        if key in seen:
            return
        seen.add(key)
        try:
            names = fs.listdir(v)
        except OSError:
            return
        for n in names:
            child = v.rstrip("/") + "/" + n
            yield child
            if fs.isdir(child) and (_is_home_link(fs, child)
                                    or not (fs.real(child) and os.path.islink(fs.real(child)))):
                yield from go(child)
    yield from go(vpath)


# -- ls ----------------------------------------------------------------------------------

@command("ls", group="files", usage="ls [-la1h] [path…]", h_flag=True)
def ls(ctx, args):
    opts, paths = options(args, flags="la1hA")
    fs = ctx.fs
    paths = paths or ["."]
    status = 0
    many = len(paths) > 1
    for n, p in enumerate(paths):
        if not fs.exists(p):
            ctx.err(ctx.t("no_such", cmd="ls", path=p))
            status = 2
            continue
        if fs.isdir(p):
            names = fs.listdir(p)
            if not (opts.get("a") or opts.get("A")):
                names = [x for x in names if not x.startswith(".")]
            folder = fs.abs(p)
            entries = [(x, folder.rstrip("/") + "/" + x) for x in names]
            if many:
                ctx.out(("\n" if n else "") + f"{p}:\n")
        else:
            entries = [(p, fs.abs(p))]
        if opts.get("l"):
            for name, v in entries:
                ctx.out(_long(ctx, name, v, opts.get("h")) + "\n")
        else:
            shown = [_coloured(ctx, name, v) for name, v in entries]
            if opts.get("1") or not ctx.tty:
                ctx.out("".join(s + "\n" for s, _ in shown))
            elif shown:
                ctx.out(_grid(shown, ctx.session.cols) + "\n")
    return status


def _coloured(ctx, name, v):
    """(text with colour, its visible length)."""
    if not ctx.tty:
        return name, len(name)
    fs = ctx.fs
    if fs.isdir(v):
        return f"{style.BOLD}{style.ACCENT}{name}{style.OFF}", len(name)
    real = fs.real(v)
    if real and os.path.islink(real):
        return f"{style.OK}{name}{style.OFF}", len(name)
    return name, len(name)


def _grid(items, cols):
    width = max(n for _, n in items) + 2
    per = max(1, cols // width)
    rows = (len(items) + per - 1) // per
    lines = []
    for r in range(rows):
        cells = []
        for c in range(per):
            i = c * rows + r
            if i < len(items):
                text, n = items[i]
                cells.append(text + " " * (width - n))
        lines.append("".join(cells).rstrip())
    return "\n".join(lines)


def _long(ctx, name, v, human):
    fs = ctx.fs
    if fs.is_virtual(v):
        mode, size, when = "dr-xr-xr-x", 0, time.time()
    else:
        s = os.lstat(fs.real(v))
        mode, size, when = st.filemode(s.st_mode), s.st_size, s.st_mtime
    size = _human(size) if human else str(size)
    stamp = time.strftime("%b %d %H:%M" if time.time() - when < 180 * 86400 else "%b %d  %Y", time.localtime(when))
    text, _ = _coloured(ctx, name, v)
    return f"{mode} {size:>7} {stamp} {text}"


# -- reading -------------------------------------------------------------------------------

@command("cat", group="files", usage="cat [-n] [file…]")
def cat(ctx, args):
    opts, paths = options(args, flags="n")
    for name, text in _inputs(ctx, "cat", paths):
        if opts.get("n"):
            lines = text.splitlines(True)
            text = "".join(f"{i:6}\t{l}" for i, l in enumerate(lines, 1))
        ctx.out(text)
    return 1 if ctx.failed else 0


@command("head", group="text", usage="head [-n lines] [file…]")
def head(ctx, args):
    opts, paths = options(args, values="n", long={"lines": "n"})
    n = int(opts.get("n", 10))
    files = list(_inputs(ctx, "head", paths))
    for i, (name, text) in enumerate(files):
        if len(files) > 1:
            ctx.out(("\n" if i else "") + f"==> {name} <==\n")
        ctx.out("".join(text.splitlines(True)[:n]))
    return 1 if ctx.failed else 0


@command("tail", group="text", usage="tail [-n lines] [-f] [file…]")
def tail(ctx, args):
    opts, paths = options(args, flags="fF", values="n", long={"lines": "n", "follow": "f"})
    n = int(opts.get("n", 10))
    files = list(_inputs(ctx, "tail", paths))
    for i, (name, text) in enumerate(files):
        if len(files) > 1:
            ctx.out(("\n" if i else "") + f"==> {name} <==\n")
        lines = text.splitlines(True)
        ctx.out("".join(lines[-n:] if n else []))
    if (opts.get("f") or opts.get("F")) and len(paths) == 1 and files:
        first, ctx._out = ctx.text(), []
        return _Follow(ctx, paths[0], first)
    return 1 if ctx.failed else 0


class _Follow(Stream):
    """tail -f: what is added to a file, once a second."""

    def __init__(self, ctx, path, first=""):
        self.ctx, self.path, self.first = ctx, path, first
        self.real = ctx.fs.real(path)
        self.at = os.path.getsize(self.real)
        self._stop = None

    def start(self, emit):
        if self.first:
            emit(self.first)
        def look():
            try:
                size = os.path.getsize(self.real)
            except OSError:
                return
            if size < self.at:      # the file was emptied or rotated
                self.at = 0
            if size > self.at:
                with open(self.real, "rb") as f:
                    f.seek(self.at)
                    data = f.read(size - self.at)
                self.at = size
                emit(data.decode("utf-8", errors="replace"))
        self._stop = self.ctx.host.every(1.0, look)

    def stop(self):
        if self._stop:
            self._stop()


@command("less", group="files", usage="less [file]", aliases=("more",))
def less(ctx, args):
    _, paths = options(args)
    files = list(_inputs(ctx, "less", paths[:1]))
    if not files:
        return 1
    if not ctx.tty:
        ctx.out(files[0][1])
        return 0
    return Pager(files[0][1], ctx.t)


class Pager(App):
    """A page at a time: space/b, arrows, g/G, q."""

    def __init__(self, text, t):
        self.lines = text.expandtabs(4).splitlines() or [""]
        self.t = t
        self.top = 0

    def start(self, session):
        self.s = session
        session.raw("\x1b[?1049h\x1b[?25l")
        self.draw()

    @property
    def page(self):
        return max(1, self.s.rows - 1)

    def draw(self):
        cols = self.s.cols
        out = ["\x1b[H\x1b[2J"]
        for line in self.lines[self.top:self.top + self.page]:
            out.append(line[:cols] + "\r\n")
        end = min(len(self.lines), self.top + self.page)
        pct = 100 if len(self.lines) <= self.page else int(end * 100 / len(self.lines))
        out.append(f"\x1b[{self.page + 1};1H{style.DIM}{self.t('less_keys')} · {pct}%{style.OFF}")
        self.s.raw("".join(out))

    def key(self, k):
        last = max(0, len(self.lines) - self.page)
        if k in ("q", "Q", "esc", "ctrl-c"):
            self.s.raw("\x1b[?25h\x1b[?1049l")
            return self.s.app_done(0)
        if k in (" ", "pgdn", "f", "ctrl-d"):
            self.top = min(last, self.top + self.page)
        elif k in ("b", "pgup"):
            self.top = max(0, self.top - self.page)
        elif k in ("down", "j", "enter"):
            self.top = min(last, self.top + 1)
        elif k in ("up", "k"):
            self.top = max(0, self.top - 1)
        elif k in ("g", "home"):
            self.top = 0
        elif k in ("G", "end"):
            self.top = last
        self.draw()

    def resize(self, cols, rows):
        self.draw()


@command("grep", group="text", usage="grep [-ivncrlEF] pattern [file…]")
def grep(ctx, args):
    opts, rest = options(args, flags="ivncrlEFHh", values="e")   # -E: the patterns are extended already
    if "e" in opts:
        pattern, paths = opts["e"], rest
    elif rest:
        pattern, paths = rest[0], rest[1:]
    else:
        raise UsageError("pattern")
    flags = re.IGNORECASE if opts.get("i") else 0
    try:
        rx = re.compile(re.escape(pattern) if opts.get("F") else pattern, flags)
    except re.error as e:
        ctx.err(f"grep: {e}")
        return 2
    if opts.get("r"):
        files = []
        for p in paths or ["."]:
            if ctx.fs.isdir(p):
                files += [v for v in _walk(ctx.fs, ctx.fs.abs(p)) if not ctx.fs.isdir(v)]
            else:
                files.append(p)
        base = ctx.fs.cwd.rstrip("/") + "/"
        paths = [f[len(base):] if f.startswith(base) else f for f in files]
    named = (len(paths) > 1 or opts.get("r") or opts.get("H")) and not opts.get("h")
    found = False
    for name, text in _inputs(ctx, "grep", paths):
        if "\x00" in text[:1024]:
            continue
        count = 0
        for i, line in enumerate(text.splitlines(), 1):
            hit = bool(rx.search(line))
            if hit == bool(opts.get("v")):
                continue
            count += 1
            found = True
            if opts.get("l"):
                break
            if opts.get("c"):
                continue
            shown = line
            if ctx.tty and not opts.get("v"):
                shown = rx.sub(lambda m: f"{style.BAD}{style.BOLD}{m.group(0)}{style.OFF}", line)
            prefix = ""
            if named:
                prefix += (f"{style.ACCENT}{name}{style.OFF}:" if ctx.tty else f"{name}:")
            if opts.get("n"):
                prefix += f"{i}:"
            ctx.out(prefix + shown + "\n")
        if opts.get("l") and count:
            ctx.out(f"{name}\n")
        elif opts.get("c"):
            ctx.out((f"{name}:" if named else "") + f"{count}\n")
    return 2 if ctx.failed and not found else (0 if found else 1)


@command("find", group="files", usage="find [path…] [-name pattern] [-type f|d]")
def find(ctx, args):
    paths, name, kind = [], None, None
    i = 0
    while i < len(args):
        if args[i] in ("-name", "-iname") and i + 1 < len(args):
            name, nocase = args[i + 1], args[i] == "-iname"
            i += 2
        elif args[i] == "-type" and i + 1 < len(args):
            kind = args[i + 1]
            i += 2
        elif args[i].startswith("-"):
            raise UsageError(args[i])
        else:
            paths.append(args[i])
            i += 1
    fs = ctx.fs
    for p in paths or ["."]:
        if not fs.exists(p):
            ctx.err(ctx.t("no_such", cmd="find", path=p))
            continue
        root = fs.abs(p)
        shown_root = p.rstrip("/") or "/"
        for v in [root] + list(_walk(fs, root) if fs.isdir(root) else []):
            base = os.path.basename(v) or v
            if name and not (fnmatch.fnmatch(base.lower(), name.lower()) if nocase else fnmatch.fnmatch(base, name)):
                continue
            if kind == "d" and not fs.isdir(v) or kind == "f" and fs.isdir(v):
                continue
            ctx.out(shown_root + v[len(root):] + "\n" if v != root else shown_root + "\n")
    return 0


@command("wc", group="text", usage="wc [-lwc] [file…]")
def wc(ctx, args):
    opts, paths = options(args, flags="lwc")
    which = [k for k in "lwc" if opts.get(k)] or ["l", "w", "c"]
    total = {"l": 0, "w": 0, "c": 0}
    files = list(_inputs(ctx, "wc", paths))
    for name, text in files:
        counts = {"l": text.count("\n"), "w": len(text.split()), "c": len(text.encode("utf-8"))}
        for k in total:
            total[k] += counts[k]
        ctx.out(" ".join(f"{counts[k]:>7}" for k in which) + (f" {name}" if name else "") + "\n")
    if len(files) > 1:
        ctx.out(" ".join(f"{total[k]:>7}" for k in which) + " total\n")
    return 1 if ctx.failed else 0


@command("diff", group="text", usage="diff file1 file2")
def diff(ctx, args):
    _, paths = options(args, flags="u")
    if len(paths) != 2:
        raise UsageError(" ".join(paths) or "files")
    texts = list(_inputs(ctx, "diff", paths))
    if len(texts) != 2:
        return 2
    (a, ta), (b, tb) = texts
    lines = list(difflib.unified_diff(ta.splitlines(True), tb.splitlines(True), a, b))
    for line in lines:
        if not line.endswith("\n"):
            line += "\n"
        if ctx.tty and line.startswith("+") and not line.startswith("+++"):
            line = f"{style.OK}{line[:-1]}{style.OFF}\n"
        elif ctx.tty and line.startswith("-") and not line.startswith("---"):
            line = f"{style.BAD}{line[:-1]}{style.OFF}\n"
        ctx.out(line)
    return 1 if lines else 0


# -- changing ---------------------------------------------------------------------------------

def _target(fs, src, dst):
    """Where src goes: into dst when dst is a folder."""
    if fs.exists(dst) and fs.isdir(dst):
        return fs.abs(dst).rstrip("/") + "/" + os.path.basename(fs.abs(src))
    return fs.abs(dst)


@command("cp", group="files", usage="cp [-r] source… target")
def cp(ctx, args):
    opts, paths = options(args, flags="rRa")
    if len(paths) < 2:
        ctx.err(ctx.t("missing", cmd="cp"))
        return 1
    fs, status = ctx.fs, 0
    *sources, dst = paths
    if len(sources) > 1 and not fs.isdir(dst):
        ctx.err(ctx.t("not_dir", cmd="cp", path=dst))
        return 1
    for src in sources:
        if not fs.exists(src):
            ctx.err(ctx.t("no_such", cmd="cp", path=src))
            status = 1
            continue
        to = _target(fs, src, dst)
        if fs.isdir(src):
            if not (opts.get("r") or opts.get("R") or opts.get("a")):
                ctx.err(ctx.t("need_r", cmd="cp", path=src))
                status = 1
                continue
            root = fs.abs(src)
            fs.mkdir(to, parents=True)
            for v in _walk(fs, root):
                out = to + v[len(root):]
                if fs.isdir(v):
                    fs.mkdir(out, parents=True)
                else:
                    fs.write_bytes(out, fs.read_bytes(v))
        else:
            fs.write_bytes(to, fs.read_bytes(src))
    return status


@command("mv", group="files", usage="mv source… target")
def mv(ctx, args):
    _, paths = options(args, flags="f")
    if len(paths) < 2:
        ctx.err(ctx.t("missing", cmd="mv"))
        return 1
    fs, status = ctx.fs, 0
    *sources, dst = paths
    if len(sources) > 1 and not fs.isdir(dst):
        ctx.err(ctx.t("not_dir", cmd="mv", path=dst))
        return 1
    for src in sources:
        if not fs.exists(src):
            ctx.err(ctx.t("no_such", cmd="mv", path=src))
            status = 1
            continue
        to = _target(fs, src, dst)
        if _packaged(ctx, "mv", src) or _packaged(ctx, "mv", to):
            status = 1
            continue
        fs.rename(src, to)
    return status


@command("rm", group="files", usage="rm [-rf] path…")
def rm(ctx, args):
    opts, paths = options(args, flags="rRfd")
    if not paths:
        ctx.err(ctx.t("missing", cmd="rm"))
        return 1
    fs, status = ctx.fs, 0
    for p in paths:
        if not fs.exists(p):
            if not opts.get("f"):
                ctx.err(ctx.t("no_such", cmd="rm", path=p))
                status = 1
            continue
        if fs.is_virtual(p) or _packaged(ctx, "rm", p):
            status = 1
            continue
        if fs.isdir(p) and not (opts.get("r") or opts.get("R") or opts.get("d")):
            ctx.err(ctx.t("is_dir", cmd="rm", path=p))
            status = 1
            continue
        try:
            fs.remove(p, recursive=bool(opts.get("r") or opts.get("R")))
        except OSError as e:
            ctx.err(f"rm: {p}: {e.strerror}")
            status = 1
    return status


@command("mkdir", group="files", usage="mkdir [-p] folder…")
def mkdir(ctx, args):
    opts, paths = options(args, flags="p")
    if not paths:
        ctx.err(ctx.t("missing", cmd="mkdir"))
        return 1
    status = 0
    for p in paths:
        if ctx.fs.exists(p) and not opts.get("p"):
            ctx.err(ctx.t("exists", cmd="mkdir", path=p))
            status = 1
            continue
        try:
            ctx.fs.mkdir(p, parents=bool(opts.get("p")))
        except OSError as e:
            ctx.err(f"mkdir: {p}: {e.strerror}")
            status = 1
    return status


@command("touch", group="files", usage="touch file…")
def touch(ctx, args):
    _, paths = options(args)
    if not paths:
        ctx.err(ctx.t("missing", cmd="touch"))
        return 1
    for p in paths:
        if ctx.fs.exists(p):
            os.utime(ctx.fs.real(p))
        else:
            ctx.fs.write_bytes(p, b"")
    return 0
