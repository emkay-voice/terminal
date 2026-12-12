"""The small commands scripts are built of (terminal#52): test and [, true and false,
seq, printf, read, chmod, basename, dirname, expr, shift, local, set, and break,
continue and return (shell.py takes the queue away up to where they belong)."""
import os
import posixpath
import re
import stat

from . import App, UsageError, command, options


# -- test ---------------------------------------------------------------------------------

def _int(ctx, v):
    try:
        return int(v)
    except ValueError:
        raise UsageError(v) from None


def _test(ctx, a) -> bool:
    if not a:
        return False
    if a[0] == "!":
        return not _test(ctx, a[1:])
    for op, how in (("-o", any), ("-a", all)):
        if op in a[1:-1]:
            i = a.index(op, 1)
            return how((_test(ctx, a[:i]), _test(ctx, a[i + 1:])))
    if len(a) == 1:
        return a[0] != ""
    if len(a) == 2:
        op, v = a
        if op == "-z":
            return v == ""
        if op == "-n":
            return v != ""
        real = ctx.fs.real(v)
        st = None
        try:
            st = os.stat(real) if real else None
        except OSError:
            pass
        if ctx.fs.is_virtual(v):
            return op in ("-e", "-d", "-r", "-x")
        checks = {"-e": st is not None, "-f": st is not None and stat.S_ISREG(st.st_mode),
                  "-d": st is not None and stat.S_ISDIR(st.st_mode),
                  "-s": st is not None and st.st_size > 0,
                  "-r": st is not None and os.access(real, os.R_OK),
                  "-w": st is not None and os.access(real, os.W_OK),
                  "-x": st is not None and os.access(real, os.X_OK),
                  "-L": bool(real) and os.path.islink(real), "-h": bool(real) and os.path.islink(real)}
        if op in checks:
            return checks[op]
        raise UsageError(op)
    if len(a) == 3:
        x, op, y = a
        if op in ("=", "=="):
            return x == y
        if op == "!=":
            return x != y
        nums = {"-eq": lambda p, q: p == q, "-ne": lambda p, q: p != q, "-lt": lambda p, q: p < q,
                "-le": lambda p, q: p <= q, "-gt": lambda p, q: p > q, "-ge": lambda p, q: p >= q}
        if op in nums:
            return nums[op](_int(ctx, x), _int(ctx, y))
        raise UsageError(op)
    raise UsageError(" ".join(a))


@command("test", group="terminal", usage="test EXPRESSION   (also [ EXPRESSION ])")
def test(ctx, args):
    return 0 if _test(ctx, args) else 1


@command("[", group="terminal", usage="[ EXPRESSION ]")
def bracket(ctx, args):
    if not args or args[-1] != "]":
        raise UsageError("]")
    return 0 if _test(ctx, args[:-1]) else 1


@command("true", group="terminal")
def true(ctx, args):
    return 0


@command("false", group="terminal")
def false(ctx, args):
    return 1


# -- numbers and text -----------------------------------------------------------------------

@command("seq", group="text", usage="seq [first [step]] last")
def seq(ctx, args):
    opts, rest = options(args, values="s", long={"separator": "s"})
    try:
        nums = [float(a) if "." in a else int(a) for a in rest]
    except ValueError:
        raise UsageError(" ".join(rest)) from None
    if len(nums) == 1:
        first, step, last = 1, 1, nums[0]
    elif len(nums) == 2:
        first, step, last = nums[0], 1, nums[1]
    elif len(nums) == 3:
        first, step, last = nums
    else:
        raise UsageError("last")
    if step == 0:
        raise UsageError("0")
    out, x = [], first
    while (x <= last if step > 0 else x >= last) and len(out) < 1000000:
        out.append(str(x))
        x += step
    if out:
        ctx.out(opts.get("s", "\n").join(out) + "\n")
    return 0


_ESC = {"n": "\n", "t": "\t", "\\": "\\", "a": "\a", "r": "\r", "0": "\0", "e": "\x1b"}


def _escapes(text):
    return re.sub(r"\\(.)", lambda m: _ESC.get(m.group(1), "\\" + m.group(1)), text)


@command("printf", group="text", usage="printf FORMAT [arguments…]")
def printf(ctx, args):
    if not args:
        raise UsageError("FORMAT")
    fmt, rest = _escapes(args[0]), list(args[1:])
    specs = re.compile(r"%([-+ 0#]*\d*(?:\.\d+)?)([sdifxXoc%])")
    while True:
        used = [0]

        def fill(m):
            if m.group(2) == "%":
                return "%"
            v = rest.pop(0) if rest else ""
            used[0] += 1
            kind = m.group(2)
            try:
                if kind in "di":
                    return ("%" + m.group(1) + "d") % int(v or 0)
                if kind in "fxXo":
                    return ("%" + m.group(1) + kind) % (float(v or 0) if kind == "f" else int(v or 0))
                if kind == "c":
                    return v[:1]
            except ValueError:
                raise UsageError(v) from None
            return ("%" + m.group(1) + "s") % v
        ctx.out(specs.sub(fill, fmt))
        if not rest or not used[0]:
            return 0


@command("expr", group="text", usage="expr NUMBER OP NUMBER …")
def expr(ctx, args):
    from ..shell import ShellError, arith
    text = " ".join(a if a not in ("\\*",) else "*" for a in args)
    try:
        v = arith(text, ctx.env)
    except (ShellError, SyntaxError) as e:
        raise UsageError(str(e) or text) from None
    ctx.out(f"{v}\n")
    return 0 if v else 1


@command("basename", group="files", usage="basename path [suffix]")
def basename(ctx, args):
    if not args:
        raise UsageError("path")
    name = posixpath.basename(args[0].rstrip("/")) or "/"
    if len(args) > 1 and name.endswith(args[1]) and name != args[1]:
        name = name[:-len(args[1])]
    ctx.out(name + "\n")
    return 0


@command("dirname", group="files", usage="dirname path")
def dirname(ctx, args):
    if not args:
        raise UsageError("path")
    ctx.out((posixpath.dirname(args[0].rstrip("/")) or ".") + "\n")
    return 0


@command("chmod", group="files", usage="chmod +x|-x|MODE file…")
def chmod(ctx, args):
    if len(args) < 2:
        raise UsageError("file")
    mode, files = args[0], args[1:]
    for f in files:
        real = ctx.fs.real(f)
        try:
            now = os.stat(real).st_mode
            if re.fullmatch(r"[0-7]{3,4}", mode):
                new = int(mode, 8)
            else:
                m = re.fullmatch(r"([ugoa]*)([+-=])([rwx]+)", mode)
                if not m:
                    raise UsageError(mode)
                who = m.group(1) or "a"
                bits = 0
                for w in ("u", "g", "o"):
                    if w in who or "a" in who:
                        for p in m.group(3):
                            bits |= getattr(stat, f"S_I{ {'r': 'R', 'w': 'W', 'x': 'X'}[p] }{ {'u': 'USR', 'g': 'GRP', 'o': 'OTH'}[w] }")
                new = now | bits if m.group(2) == "+" else (now & ~bits if m.group(2) == "-" else (now & ~0o777) | bits)
            os.chmod(real, new & 0o7777)
        except OSError as e:
            ctx.err(ctx.t("cant_write", path=f, why=e.strerror or str(e)))
            return 1
    return 0


# -- variables and arguments ---------------------------------------------------------------

@command("shift", group="terminal", usage="shift [n]")
def shift(ctx, args):
    n = int(args[0]) if args else 1
    env = ctx.env
    count = int(env.get("#", "0") or 0)
    vals = [env.get(str(i), "") for i in range(1, count + 1)][n:]
    for i in range(1, count + 1):
        env.pop(str(i), None)
    env.update({str(i): v for i, v in enumerate(vals, 1)})
    env["@"], env["#"] = " ".join(vals), str(len(vals))
    return 0


@command("local", group="terminal", usage="local NAME=value")
def local(ctx, args):
    for a in args:
        k, _, v = a.partition("=")
        if k.isidentifier():
            ctx.env[k] = v
    return 0


@command("set", group="terminal", usage="set")
def set_(ctx, args):
    if not args:
        for k in sorted(ctx.env):
            if k.isidentifier():
                ctx.out(f"{k}={ctx.env[k]}\n")
    return 0   # set -e and the like: as a script expects, nothing changes


# -- the way through a script ---------------------------------------------------------------

def _n(args, default):
    try:
        return int(args[0]) if args else default
    except ValueError:
        raise UsageError(args[0]) from None


@command("break", group="terminal", usage="break [n]")
def break_(ctx, args):
    ctx.session.control("break", max(1, _n(args, 1)))
    return 0


@command("continue", group="terminal", usage="continue [n]")
def continue_(ctx, args):
    ctx.session.control("continue", max(1, _n(args, 1)))
    return 0


@command("return", group="terminal", usage="return [status]")
def return_(ctx, args):
    status = _n(args, int(ctx.env.get("?", "0") or 0))
    ctx.session.control("return", status)
    return status


# -- read -----------------------------------------------------------------------------------

class _Read(App):
    """read NAME …: a line from the keyboard."""

    def __init__(self, ctx, names, prompt):
        self.ctx, self.names, self.prompt, self.line = ctx, names, prompt, ""

    def start(self, session):
        self.s = session
        if self.prompt:
            session.raw(self.prompt)

    def key(self, k):
        if k == "enter":
            self.s.screen("\n")
            _assign(self.ctx.env, self.names, self.line)
            return self.s.app_done(0)
        if k in ("ctrl-c", "ctrl-d"):
            self.s.screen("\n")
            return self.s.app_done(1)
        if k == "backspace" and self.line:
            self.line = self.line[:-1]
            self.s.raw("\b \b")
        elif len(k) == 1:
            self.line += k
            self.s.raw(k)


def _assign(env, names, line):
    names = names or ["REPLY"]
    parts = line.split(None, len(names) - 1)
    for i, name in enumerate(names):
        env[name] = parts[i] if i < len(parts) else ""


@command("read", group="terminal", usage="read [-p prompt] NAME…")
def read(ctx, args):
    opts, names = options(args, flags="r", values="p", long={"prompt": "p"})
    if ctx.stdin is not None:
        line = (ctx.stdin.split("\n", 1) + [""])[0]
        _assign(ctx.env, names, line)
        return 0 if ctx.stdin else 1
    return _Read(ctx, names, opts.get("p", ""))
