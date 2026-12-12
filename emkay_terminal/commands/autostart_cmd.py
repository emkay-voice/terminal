"""autostart on | off | status | edit | run (terminal#17)."""
import os

from .. import autostart as auto
from . import UsageError, command


def _complete(session, args, word):
    if not args:
        return [w for w in ("on", "off", "status", "edit", "run") if w.startswith(word)]
    return []


@command("autostart", group="terminal", usage="autostart on | off | status | edit | run", complete=_complete)
def autostart(ctx, args):
    sub = args[0] if args else "status"
    home = ctx.fs.real(ctx.fs.home) or os.path.expanduser("~")
    path = auto.script_path(home)
    shown = "~/.emkay/autostart.sh"
    if sub == "on":
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(auto.TEMPLATE)
        auto.turn(True)
        hook = getattr(ctx.host, "autostart", None)
        how = hook(True) if hook else None
        ctx.out(ctx.t("autostart.on", file=shown) + "\n")
        if how:
            ctx.out(how + "\n")
        ctx.out(ctx.t("autostart.edit") + "\n")
        return 0
    if sub == "off":
        auto.turn(False)
        hook = getattr(ctx.host, "autostart", None)
        if hook:
            hook(False)
        ctx.out(ctx.t("autostart.off") + "\n")
        return 0
    if sub == "status":
        ctx.out(ctx.t("autostart.is_on" if auto.is_on() else "autostart.is_off", file=shown) + "\n")
        if not os.path.exists(path):
            ctx.out(ctx.t("autostart.no_script", file=shown) + "\n")
        return 0
    if sub == "edit":
        from .edit import nano
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(auto.TEMPLATE)
        return nano(ctx, [path])
    if sub == "run":
        if not os.path.exists(path):
            ctx.err(ctx.t("autostart.no_script", file=shown))
            return 1
        with open(path, encoding="utf-8") as f:
            out = ctx.session.run_script(f.read(), keep=False)
        if out:
            ctx.out(out)
        return 0
    raise UsageError(sub)
