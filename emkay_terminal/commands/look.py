"""Looking around (terminal#9): tree stat file which type date cal whoami hostname
env export unset alias unalias man."""
import calendar
import datetime
import os
import shlex
import stat as st
import time

from .. import style
from . import REGISTRY, UsageError, command, options
from .core import help_, man_page
from .files import _human


@command("tree", group="files", usage="tree [-L depth] [-a] [folder]")
def tree(ctx, args):
    opts, paths = options(args, flags="ad", values="L")
    fs = ctx.fs
    root = fs.abs(paths[0] if paths else ".")
    if not fs.isdir(root):
        ctx.err(ctx.t("no_such", cmd="tree", path=paths[0] if paths else "."))
        return 1
    depth = int(opts.get("L", 1000))
    a, o = (style.ACCENT, style.OFF) if ctx.tty else ("", "")
    counts = [0, 0]
    ctx.out(f"{a}{paths[0] if paths else '.'}{o}\n")

    def go(v, prefix, level):
        names = sorted(n for n in fs.listdir(v) if opts.get("a") or not n.startswith("."))
        if opts.get("d"):
            names = [n for n in names if fs.isdir(v.rstrip("/") + "/" + n)]
        for i, n in enumerate(names):
            p = v.rstrip("/") + "/" + n
            last = i == len(names) - 1
            d = fs.isdir(p)
            counts[0 if d else 1] += 1
            ctx.out(prefix + ("└── " if last else "├── ") + (f"{a}{n}{o}" if d else n) + "\n")
            if d and level < depth:
                go(p, prefix + ("    " if last else "│   "), level + 1)

    go(root, "", 1)
    ctx.out("\n" + ctx.t("tree.count", dirs=counts[0], files=counts[1]) + "\n")
    return 0


@command("stat", group="files", usage="stat file…")
def stat(ctx, args):
    _, paths = options(args)
    if not paths:
        raise UsageError("file")
    status = 0
    for p in paths:
        if not ctx.fs.exists(p):
            ctx.err(ctx.t("no_such", cmd="stat", path=p))
            status = 1
            continue
        s = ctx.fs.stat(p)
        kind = ctx.t("stat.folder") if st.S_ISDIR(s.st_mode) else ctx.t("stat.file")
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s.st_mtime))
        ctx.out(f"  {ctx.t('stat.name')}: {p}\n"
                f"  {ctx.t('stat.size')}: {s.st_size} ({_human(s.st_size)})   {kind}\n"
                f"  {ctx.t('stat.mode')}: {st.filemode(s.st_mode)}\n"
                f"  {ctx.t('stat.changed')}: {when}\n")
        own = ctx.fs.owner(p)
        if own:
            ctx.out(f"  {ctx.t('stat.skill')}: {own}\n")
    return status


_KINDS = {".py": "Python", ".json": "JSON", ".yml": "YAML", ".yaml": "YAML", ".md": "Markdown",
          ".dialog": "dialog (OVOS)", ".intent": "intent (OVOS)", ".voc": "vocabulary (OVOS)",
          ".entity": "entity (OVOS)", ".rx": "regex (OVOS)", ".qml": "QML", ".html": "HTML",
          ".js": "JavaScript", ".css": "CSS", ".png": "PNG image", ".jpg": "JPEG image",
          ".jpeg": "JPEG image", ".svg": "SVG image", ".gif": "GIF image", ".mp3": "MP3 audio",
          ".wav": "WAV audio", ".ogg": "Ogg audio", ".txt": "text", ".toml": "TOML", ".cfg": "config",
          ".sh": "shell script", ".whl": "Python wheel", ".zip": "zip archive"}


@command("file", group="files", usage="file file…")
def file(ctx, args):
    _, paths = options(args)
    if not paths:
        raise UsageError("file")
    status = 0
    for p in paths:
        if not ctx.fs.exists(p):
            ctx.err(ctx.t("no_such", cmd="file", path=p))
            status = 1
            continue
        if ctx.fs.isdir(p):
            kind = ctx.t("stat.folder")
        else:
            kind = _KINDS.get(os.path.splitext(p)[1].lower())
            if not kind:
                head = ctx.fs.read_bytes(p)[:512]
                if not head:
                    kind = ctx.t("file.empty")
                else:
                    try:
                        head.decode("utf-8")
                        kind = "text"
                    except UnicodeDecodeError:
                        kind = "data"
        ctx.out(f"{p}: {kind}\n")
    return status


@command("which", group="terminal", usage="which command…", aliases=("type",))
def which(ctx, args):
    if not args:
        raise UsageError("command")
    status = 0
    for name in args:
        if name in ctx.session.aliases:
            ctx.out(ctx.t("which.alias", name=name, value=ctx.session.aliases[name]) + "\n")
        elif name in REGISTRY:
            cmd = REGISTRY[name]
            ctx.out(ctx.t("which.builtin", name=name, group=cmd.group) + "\n")
        else:
            ctx.err(ctx.t("which.none", name=name))
            status = 1
    return status


@command("date", group="system", usage="date [-u] [-I] [+format]")
def date(ctx, args):
    opts, rest = options(args, flags="uI")
    now = datetime.datetime.now(datetime.timezone.utc) if opts.get("u") else datetime.datetime.now().astimezone()
    if rest and rest[0].startswith("+"):
        ctx.out(now.strftime(rest[0][1:]) + "\n")
    elif opts.get("I"):
        ctx.out(now.date().isoformat() + "\n")
    else:
        ctx.out(now.strftime("%a %d %b %Y %H:%M:%S %Z") + "\n")
    return 0


@command("cal", group="system", usage="cal [[month] year]")
def cal(ctx, args):
    today = datetime.date.today()
    try:
        nums = [int(a) for a in args]
    except ValueError:
        raise UsageError(args[0])
    year, month = today.year, today.month
    if len(nums) == 1:
        year = nums[0]
    elif len(nums) >= 2:
        month, year = nums[0], nums[1]
    c = calendar.TextCalendar(firstweekday=0)
    if len(nums) == 1:
        ctx.out(c.formatyear(year))
        return 0
    text = c.formatmonth(year, month)
    if ctx.tty and (year, month) == (today.year, today.month):
        lines = text.split("\n")
        mark = f"{today.day:2}"
        for i in range(2, len(lines)):
            cells = [lines[i][j:j + 2] for j in range(0, len(lines[i]), 3)]
            if mark in cells:
                j = cells.index(mark) * 3
                lines[i] = lines[i][:j] + style.ACCENT + style.BOLD + mark + style.OFF + lines[i][j + 2:]
                break
        text = "\n".join(lines)
    ctx.out(text)
    return 0


@command("whoami", group="system")
def whoami(ctx, args):
    ctx.out(ctx.env.get("USER", "emkay") + "\n")
    return 0


@command("hostname", group="system")
def hostname(ctx, args):
    import platform
    from .. import sysfiles
    ctx.out((sysfiles.hostname(ctx.host) if sysfiles.here(ctx.host) else platform.node()) + "\n")   # as uname -n
    return 0


@command("env", group="terminal", aliases=("printenv",))
def env(ctx, args):
    if args:
        for a in args:
            if a in ctx.env:
                ctx.out(ctx.env[a] + "\n")
        return 0
    for k in sorted(ctx.env):
        if k != "?":
            ctx.out(f"{k}={ctx.env[k]}\n")
    return 0


@command("export", group="terminal", usage="export NAME=value")
def export(ctx, args):
    if not args:
        return env(ctx, [])
    for a in args:
        name, eq, value = a.partition("=")
        if not name or not (name[0].isalpha() or name[0] == "_") or not name.replace("_", "a").isalnum():
            ctx.err(ctx.t("export.bad", name=name))
            return 1
        if eq:
            ctx.env[name] = value
    return 0


@command("unset", group="terminal", usage="unset NAME…")
def unset(ctx, args):
    for a in args:
        ctx.env.pop(a, None)
    return 0


@command("alias", group="terminal", usage="alias [name='command …']")
def alias(ctx, args):
    s = ctx.session
    if not args:
        for k in sorted(s.aliases):
            ctx.out(f"alias {k}={shlex.quote(s.aliases[k])}\n")
        return 0
    status = 0
    for a in args:
        name, eq, value = a.partition("=")
        if not eq:
            if name in s.aliases:
                ctx.out(f"alias {name}={shlex.quote(s.aliases[name])}\n")
            else:
                ctx.err(ctx.t("alias.none", name=name))
                status = 1
            continue
        if not name or " " in name:
            ctx.err(ctx.t("alias.none", name=name))
            status = 1
            continue
        s.aliases[name] = value
    s.save_aliases()
    return status


@command("unalias", group="terminal", usage="unalias name… | -a")
def unalias(ctx, args):
    s = ctx.session
    if args == ["-a"]:
        s.aliases.clear()
    else:
        for a in args:
            if s.aliases.pop(a, None) is None:
                ctx.err(ctx.t("alias.none", name=a))
    s.save_aliases()
    return 0


@command("man", group="terminal", usage="man <command>")
def man(ctx, args):
    if not args:
        return help_(ctx, [])
    return man_page(ctx, args[0])
