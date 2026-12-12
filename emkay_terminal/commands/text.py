"""Text tools for pipes (terminal#9): sort uniq cut tr sed nl tee rev column."""
import re

from . import UsageError, command, options
from .files import _inputs


def _all(ctx, cmd, paths):
    return "".join(text if text.endswith("\n") or not text else text + "\n"
                   for _, text in _inputs(ctx, cmd, paths))


def _done(ctx):
    return 1 if ctx.failed else 0


@command("sort", group="text", usage="sort [-r] [-n] [-u] [file…]")
def sort(ctx, args):
    opts, paths = options(args, flags="rnuf")
    lines = _all(ctx, "sort", paths).splitlines()

    def num(s):
        m = re.match(r"\s*(-?\d+(?:\.\d+)?)", s)
        return (0, float(m.group(1)), s) if m else (-1, 0.0, s)

    key = num if opts.get("n") else ((lambda s: s.lower()) if opts.get("f") else None)
    lines.sort(key=key, reverse=bool(opts.get("r")))
    if opts.get("u"):
        seen, out = set(), []
        for l in lines:
            if l not in seen:
                seen.add(l)
                out.append(l)
        lines = out
    ctx.out("".join(l + "\n" for l in lines))
    return _done(ctx)


@command("uniq", group="text", usage="uniq [-c] [-d] [file]")
def uniq(ctx, args):
    opts, paths = options(args, flags="cd")
    groups = []
    for l in _all(ctx, "uniq", paths).splitlines():
        if groups and groups[-1][0] == l:
            groups[-1][1] += 1
        else:
            groups.append([l, 1])
    for l, n in groups:
        if opts.get("d") and n < 2:
            continue
        ctx.out(f"{n:7} {l}\n" if opts.get("c") else l + "\n")
    return _done(ctx)


def _fields(spec):
    """'1,3-4,6-' → a test for 1-based field numbers."""
    parts = []
    for p in spec.split(","):
        a, dash, b = p.partition("-")
        try:
            lo = int(a) if a else 1
            hi = (int(b) if b else 10 ** 9) if dash else lo
        except ValueError:
            raise UsageError(spec)
        parts.append((lo, hi))
    return lambda n: any(lo <= n <= hi for lo, hi in parts)


@command("cut", group="text", usage="cut -d sep -f fields | -c chars [file…]")
def cut(ctx, args):
    opts, paths = options(args, values="dfc", long={"delimiter": "d", "fields": "f", "characters": "c"})
    if "f" not in opts and "c" not in opts:
        raise UsageError("-f")
    for l in _all(ctx, "cut", paths).splitlines():
        if "c" in opts:
            want = _fields(opts["c"])
            ctx.out("".join(ch for i, ch in enumerate(l, 1) if want(i)) + "\n")
            continue
        d = opts.get("d", "\t")
        if d not in l:
            ctx.out(l + "\n")
            continue
        want = _fields(opts["f"])
        ctx.out(d.join(f for i, f in enumerate(l.split(d), 1) if want(i)) + "\n")
    return _done(ctx)


def _set(s):
    """tr sets: a-z ranges, \\n \\t, and [:upper:]-style classes."""
    classes = {"[:upper:]": "ABCDEFGHIJKLMNOPQRSTUVWXYZÆØÅ", "[:lower:]": "abcdefghijklmnopqrstuvwxyzæøå",
               "[:digit:]": "0123456789", "[:space:]": " \t\n\r\f\v"}
    for k, v in classes.items():
        s = s.replace(k, v)
    s = s.replace("\\n", "\n").replace("\\t", "\t")
    out, i = [], 0
    while i < len(s):
        if i + 2 < len(s) and s[i + 1] == "-":
            out += [chr(c) for c in range(ord(s[i]), ord(s[i + 2]) + 1)]
            i += 3
        else:
            out.append(s[i])
            i += 1
    return out


@command("tr", group="text", usage="tr [-d] [-s] set1 [set2]")
def tr(ctx, args):
    opts, sets = options(args, flags="ds")
    text = ctx.stdin or ""
    if not sets:
        raise UsageError("set1")
    a = _set(sets[0])
    if opts.get("d"):
        text = "".join(ch for ch in text if ch not in a)
    elif len(sets) > 1:
        b = _set(sets[1])
        table = {ord(ch): b[min(i, len(b) - 1)] for i, ch in enumerate(a)} if b else {}
        text = text.translate(table)
    if opts.get("s"):
        squeeze = set(_set(sets[-1]))
        text = re.sub("|".join(f"(?:{re.escape(c)})+" for c in squeeze) or "(?!)",
                      lambda m: m.group(0)[0], text)
    ctx.out(text)
    return 0


def _bre(rx):
    r"""sed's basic regex to Python's: \( \) \{ \} \+ \? \| are the special ones there."""
    out, i = [], 0
    while i < len(rx):
        ch = rx[i]
        if ch == "\\" and i + 1 < len(rx) and rx[i + 1] in "(){}+?|":
            out.append(rx[i + 1])
            i += 2
            continue
        out.append("\\" + ch if ch in "(){}+?|" else ch)
        if ch == "\\" and i + 1 < len(rx):
            out.append(rx[i + 1])
            i += 1
        i += 1
    return "".join(out)


def _sed_expr(e, extended=False):
    """s/old/new/flags with any separator; old is a regex (basic, or extended with -E),
    & and \\1 work in new."""
    if len(e) < 2 or e[0] != "s":
        raise UsageError(e)
    sep = e[1]
    parts = re.split(r"(?<!\\)" + re.escape(sep), e[2:])
    if len(parts) != 3:
        raise UsageError(e)
    old, new, flags = parts
    new = re.sub(r"(?<!\\)&", r"\\g<0>", new.replace("\\" + sep, sep))
    count = 0 if "g" in flags else 1
    try:
        old = old.replace("\\" + sep, sep)
        rx = re.compile(old if extended else _bre(old), re.I if "i" in flags or "I" in flags else 0)
    except re.error as err:
        raise UsageError(str(err))
    return lambda line: rx.sub(new, line, count=count)


@command("sed", group="text", usage="sed [-i] [-E] 's/old/new/g' [file…]")
def sed(ctx, args):
    opts, rest = options(args, flags="inEr", values="e")
    exprs = [opts["e"]] if "e" in opts else []
    if not exprs:
        if not rest:
            raise UsageError("s/old/new/")
        exprs, rest = [rest[0]], rest[1:]
    subs = [_sed_expr(e, extended=bool(opts.get("E") or opts.get("r"))) for e in exprs]

    def run(text):
        out = []
        for l in text.splitlines(True):
            end = "\n" if l.endswith("\n") else ""
            body = l[:-1] if end else l
            for s in subs:
                body = s(body)
            out.append(body + end)
        return "".join(out)

    if opts.get("i"):
        if not rest:
            raise UsageError("-i file")
        for name, text in _inputs(ctx, "sed", rest):
            ctx.fs.write_text(name, run(text))
        return _done(ctx)
    for _, text in _inputs(ctx, "sed", rest):
        ctx.out(run(text))
    return _done(ctx)


@command("nl", group="text", usage="nl [file…]")
def nl(ctx, args):
    _, paths = options(args)
    n = 0
    for l in _all(ctx, "nl", paths).splitlines():
        if l.strip():
            n += 1
            ctx.out(f"{n:6}\t{l}\n")
        else:
            ctx.out("\n")
    return _done(ctx)


@command("tee", group="text", usage="tee [-a] file…")
def tee(ctx, args):
    opts, paths = options(args, flags="a")
    text = ctx.stdin or ""
    for p in paths:
        ctx.fs.write_text(p, text, append=bool(opts.get("a")))
    ctx.out(text)
    return 0


@command("rev", group="text", usage="rev [file…]")
def rev(ctx, args):
    _, paths = options(args)
    for l in _all(ctx, "rev", paths).splitlines():
        ctx.out(l[::-1] + "\n")
    return _done(ctx)


@command("column", group="text", usage="column -t [-s sep] [file…]")
def column(ctx, args):
    opts, paths = options(args, flags="t", values="s")
    lines = _all(ctx, "column", paths).splitlines()
    if not opts.get("t"):
        ctx.out("".join(l + "\n" for l in lines))
        return _done(ctx)
    sep = opts.get("s")
    rows = [(l.split(sep) if sep else l.split()) for l in lines if l.strip()]
    widths = {}
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths.get(i, 0), len(c))
    for r in rows:
        ctx.out("  ".join(c.ljust(widths[i]) if i < len(r) - 1 else c for i, c in enumerate(r)) + "\n")
    return _done(ctx)
