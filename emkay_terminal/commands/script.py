"""Scripts (terminal#17): sh and source (also .).

A script is the terminal's own commands, as sh has them: pipes, > and >>, &&,
||, ;, $VARIABLES, $1 … $@, $( … ), $(( … )), # comments, and if/elif/else,
for, while/until, case and functions (shell.py, terminal#52). `sh` runs it on its own – cd,
export and alias in it don't stay – `source` runs it here, so they do.
~/.emkayrc is sourced when the terminal opens.
"""
from . import UsageError, command


def _run(ctx, args, keep, cmd):
    if not args:
        raise UsageError("file")
    if args[0] == "-c":                  # sh -c "commands"
        if len(args) < 2:
            raise UsageError("-c")
        out = ctx.session.run_script(args[1], args[2:], keep=keep)
        if out:
            ctx.out(out)
        return 0
    path = args[0]
    if not ctx.fs.exists(path):
        ctx.err(ctx.t("no_such", cmd=cmd, path=path))
        return 1
    if ctx.fs.isdir(path):
        ctx.err(ctx.t("is_dir", cmd=cmd, path=path))
        return 1
    out = ctx.session.run_script(ctx.fs.read_text(path), args[1:], keep=keep)
    if out:
        ctx.out(out)
    return 0


@command("sh", group="terminal", usage="sh <file> [arguments…] | sh -c \"commands\"", aliases=("bash",))
def sh(ctx, args):
    return _run(ctx, args, False, "sh")


@command("source", group="terminal", usage="source <file> [arguments…]", aliases=(".",))
def source(ctx, args):
    return _run(ctx, args, True, "source")
