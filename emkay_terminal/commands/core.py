"""The terminal's own commands: help, clear, history, echo, exit, pwd, cd."""
from .. import style
from . import REGISTRY, command

#: The order help shows the groups in.
GROUPS = ["files", "text", "git", "ovos", "bus", "system", "net", "emkay", "terminal", "fun", "plugins", "other"]


def describe(t, cmd):
    """A command's line in help: the terminal's own words, else what a plugin gave."""
    return t("cmd." + cmd.name) if t.has("cmd." + cmd.name) else (cmd.help or "")


@command("help", group="terminal", usage="help [command]", aliases=("ovos-help",))
def help_(ctx, args):
    t = ctx.t
    if args:
        cmd = REGISTRY.get(args[0])
        if not cmd:
            ctx.err(t("not_found", cmd=args[0]))
            return 1
        b, o = (style.BOLD, style.OFF) if ctx.tty else ("", "")
        ctx.out(f"{b}{cmd.name}{o} – {describe(t, cmd)}\n")
        ctx.out(t("usage", usage=cmd.usage) + "\n")
        if t.has("more." + cmd.name):
            ctx.out("\n" + t("more." + cmd.name) + "\n")
        if cmd.aliases:
            ctx.out(t("aliases", names=", ".join(cmd.aliases)) + "\n")
        return 0
    seen, groups = set(), {}
    for name, cmd in REGISTRY.items():
        if cmd.name in seen:
            continue
        seen.add(cmd.name)
        groups.setdefault(cmd.group, []).append(cmd)
    width = max(len(c.name) for g in groups.values() for c in g) + 2
    a, d, o = (style.ACCENT, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    for g in sorted(groups, key=lambda g: GROUPS.index(g) if g in GROUPS else len(GROUPS)):
        ctx.out(f"\n{a}{t('group.' + g) if t.has('group.' + g) else g}{o}\n")
        for cmd in sorted(groups[g], key=lambda c: c.name):
            ctx.out(f"  {cmd.name.ljust(width)}{d}{describe(t, cmd)}{o}\n")
    ctx.out(f"\n{t('help_more')}\n")
    return 0


@command("clear", group="terminal")
def clear(ctx, args):
    ctx.session.raw("\x1b[H\x1b[2J\x1b[3J")
    return 0


@command("history", group="terminal", usage="history [-c]")
def history(ctx, args):
    if args[:1] == ["-c"]:
        ctx.session.history = []
        ctx.session._save_history()
        return 0
    hist = ctx.session.history
    for i, line in enumerate(hist, 1):
        ctx.out(f"{i:5}  {line}\n")
    return 0


@command("echo", group="text", usage="echo [-n] [text…]")
def echo(ctx, args):
    newline = True
    if args[:1] == ["-n"]:
        newline, args = False, args[1:]
    ctx.out(" ".join(args) + ("\n" if newline else ""))
    return 0


@command("exit", group="terminal", aliases=("logout",))
def exit_(ctx, args):
    ctx.session.close()
    return 0


@command("pwd", group="files")
def pwd(ctx, args):
    ctx.out(ctx.fs.cwd + "\n")
    return 0


@command("cd", group="files", usage="cd [folder]")
def cd(ctx, args):
    fs = ctx.fs
    target = args[0] if args else "~"
    if target == "-":
        target = ctx.env.get("OLDPWD", fs.cwd)
    path = fs.abs(target)
    if not fs.exists(path):
        ctx.err(ctx.t("no_such", cmd="cd", path=target))
        return 1
    if not fs.isdir(path):
        ctx.err(ctx.t("not_dir", cmd="cd", path=target))
        return 1
    ctx.env["OLDPWD"], fs.cwd = fs.cwd, path
    ctx.env["PWD"] = path
    return 0
