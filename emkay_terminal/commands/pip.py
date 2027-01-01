"""pip install / uninstall / list (terminal#7, #14).

The Host installs: on a real machine Python's own pip, in Emkay its small
pip in the browser (ovos-core's installer over the bus, as the store and
*From GitHub* install). A folder cloned with `git clone` and not changed
since is installed from its commit on GitHub; one with changes is loaded
with `emkay skills load` instead, so what runs is what's in the folder.
"""
from . import Later, UsageError, command, options
from .git import _root, _state, changes


def _spec(ctx, what):
    """A requirement for pip: a folder cloned with git becomes git+https://…@commit."""
    if ctx.fs.exists(what) and ctx.fs.isdir(what):
        root = _root(ctx.fs, what)
        if not root:
            ctx.err(ctx.t("pip.folder"))
            return None
        if any(changes(root)):
            ctx.err(ctx.t("pip.changed", path=what))
            return None
        st = _state(root)
        return f"git+https://github.com/{st['owner']}/{st['repo']}@{st['sha']}"
    return what


@command("pip", group="ovos", usage="pip install <package|git+url|folder> | uninstall <package> | list")
def pip(ctx, args):
    if not args:
        raise UsageError("install|uninstall|list")
    sub, rest = args[0], args[1:]
    if sub == "list":
        from importlib import metadata
        rows = sorted({(d.metadata["Name"], d.version) for d in metadata.distributions()}, key=lambda r: r[0].lower())
        width = max((len(n) for n, _ in rows), default=10) + 2
        for name, version in rows:
            ctx.out(f"{name.ljust(width)}{version}\n")
        return 0
    if sub not in ("install", "uninstall"):
        raise UsageError(sub)
    # --pre, as OpenVoiceOS' own instructions say; Emkay's Host has no pre=, it takes the alphas anyway
    pre = "--pre" in rest
    rest = [a for a in rest if a != "--pre"]
    _, packages = options(rest, flags="Uqy", long={"upgrade": "U", "yes": "y", "quiet": "q"})
    if not packages:
        raise UsageError("package")
    if sub == "install":
        packages = [_spec(ctx, p) for p in packages]
        if None in packages:
            return 1
    fn = getattr(ctx.host, "pip", None)
    if fn is None:
        ctx.err(ctx.t("not_here", what="pip"))
        return 1
    ctx.session.screen(ctx.t("pip.working", what=" ".join(packages)) + "\n")
    # pip's own lines (Collecting …, Downloaded …, Successfully installed …) as they
    # come, as real pip shows them (terminal#67)
    said, to = [], {}

    def say(line):
        said.append(line)
        line = str(line).rstrip("\n") + "\n"
        if "emit" in to:
            to["emit"](line)
        else:
            ctx.session.screen(line)

    def done(result, emit):
        if not said and result.get("output"):
            emit(str(result["output"]).rstrip("\n") + "\n")
        if result.get("ok"):
            emit(ctx.t("pip.done") + "\n")
            ctx.fs.forget()
            _programs_forget()
            return 0
        emit(ctx.t("pip.failed", why=(result.get("error") or "") + (" – " + result["detail"] if result.get("detail") else "")) + "\n")
        return 1
    more = {"say": say} if _takes(fn, "say") else {}
    if pre and _takes(fn, "pre"):
        more["pre"] = True
    work = fn(sub, packages, **more)
    later = Later(ctx, work, done)
    start = later.start

    def start_saying(emit):
        to["emit"] = emit
        return start(emit)
    later.start = start_saying
    return later


def _takes(fn, name):
    """Not every Host has say= for pip's lines (terminal#67), or pre=."""
    import inspect
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params


def _programs_forget():
    from .. import programs
    from . import load_plugins
    programs.forget()      # what it installed is a command now (Tab, terminal#49)
    load_plugins(again=True)   # … also one made for the terminal (terminal#75)
