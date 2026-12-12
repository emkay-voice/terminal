"""The terminal's own commands: help, clear, history, echo, exit, pwd, cd."""
from .. import style
from . import REGISTRY, command

#: The order help shows the groups in.
GROUPS = ["files", "text", "git", "ovos", "bus", "system", "net", "emkay", "terminal", "fun", "plugins", "other"]


def describe(t, cmd):
    """A command's line in help: the terminal's own words, else what a plugin gave."""
    return t("cmd." + cmd.name) if t.has("cmd." + cmd.name) else (cmd.help or "")


def _cmd(ctx, name):
    cmd = REGISTRY.get(name)
    if not cmd:
        ctx.err(ctx.t("not_found", cmd=name))
    return cmd


def short_help(ctx, name):
    """<command> --help: as short as Linux's – how to write it, its options, one example."""
    from .helpdata import EXAMPLES
    t, cmd = ctx.t, _cmd(ctx, name)
    if not cmd:
        return 1
    b, d, o = (style.BOLD, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    ctx.out(t("usage", usage=f"{b}{cmd.usage}{o}") + "\n")
    ctx.out(describe(t, cmd) + "\n")
    if t.has("more." + cmd.name):
        ctx.out("\n" + t("more." + cmd.name) + "\n")
    examples = EXAMPLES.get(cmd.name)
    if examples:
        ctx.out(f"\n{t('man.example')}  {examples[0]}\n")
    ctx.out(f"\n{d}{t('help.man_more', cmd=cmd.name)}{o}\n")
    return 0


def man_page(ctx, name):
    """man <command>: a page like Linux's, in plain words for someone new to a terminal."""
    from .helpdata import EXAMPLES, SEE_ALSO
    t, cmd = ctx.t, _cmd(ctx, name)
    if not cmd:
        return 1
    a, b, d, o = (style.ACCENT, style.BOLD, style.DIM, style.OFF) if ctx.tty else ("", "", "", "")
    head = lambda key: f"\n{a}{b}{t(key)}{o}\n"
    ctx.out(f"{d}{cmd.name.upper()}(1){' ' * 8}Emkay Terminal{o}\n")
    ctx.out(head("man.name") + f"    {b}{cmd.name}{o} – {describe(t, cmd)}\n")
    ctx.out(head("man.synopsis") + f"    {cmd.usage}\n")
    if t.has("about." + cmd.name):
        ctx.out(head("man.description"))
        for para in t("about." + cmd.name).split("\n"):
            ctx.out(_wrap(para, ctx.session.cols, "    ") + "\n")
    if t.has("more." + cmd.name):
        ctx.out(head("man.options"))
        for line in t("more." + cmd.name).split("\n"):
            ctx.out("    " + line + "\n")
    if EXAMPLES.get(cmd.name):
        ctx.out(head("man.examples"))
        for ex in EXAMPLES[cmd.name]:
            ctx.out(f"    {b}{ex}{o}\n")
    see = [s for s in SEE_ALSO.get(cmd.name, []) if s in REGISTRY] + list(cmd.aliases)
    if see:
        ctx.out(head("man.see_also") + "    " + ", ".join(see) + "\n")
    return 0


def _wrap(text, cols, indent):
    import textwrap
    return textwrap.fill(text, width=max(40, min(cols, 100)) - 1, initial_indent=indent, subsequent_indent=indent)


@command("help", group="terminal", usage="help [command]", aliases=("ovos-help",))
def help_(ctx, args):
    t = ctx.t
    if args:
        return man_page(ctx, args[0])
    seen, groups = set(), {}
    for name, cmd in REGISTRY.items():
        if cmd.name in seen:
            continue
        seen.add(cmd.name)
        groups.setdefault(cmd.group, []).append(cmd)
    width = max(len(c.name) for g in groups.values() for c in g) + 2
    a, d, o = (style.ACCENT, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    ctx.out(f"{d}{t('help.intro')}{o}\n")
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
    status = int(args[0]) if args and args[0].lstrip("-").isdigit() else int(ctx.env.get("?", "0") or 0)
    if ctx.session.in_script():          # in a script: the script ends, not the terminal
        ctx.session.control("exit", status)
        return status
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
