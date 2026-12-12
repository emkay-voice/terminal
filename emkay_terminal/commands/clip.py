"""The clipboard (terminal#22): clip and paste.

clip puts what is piped into it (or a file) on the clipboard. The Host does it
where it can (wl-copy/xclip on a desktop, the browser's clipboard in Emkay);
otherwise the terminal sends OSC 52 – the escape sequence terminals use for the
clipboard – which also works over ssh: the log from Emkay Home in the living
room lands on the clipboard of the PC you sit at.
"""
import base64

from . import Later, command, options
from .files import _inputs

#: many terminals ignore OSC 52 beyond this
OSC52_MAX = 100_000


def osc52(text: str) -> str:
    return "\x1b]52;c;" + base64.b64encode(text.encode("utf-8")).decode("ascii") + "\x07"


@command("clip", group="text", usage="clip [file…]  |  … | clip", aliases=("clipboard", "pbcopy", "xclip"))
def clip(ctx, args):
    opts, paths = options(args, flags="po", long={"paste": "p", "out": "o"})
    if opts.get("p") or opts.get("o"):
        return paste(ctx, [])
    text = "".join(t for _, t in _inputs(ctx, "clip", paths))
    if ctx.failed:
        return 1
    if not text:
        ctx.err(ctx.t("clip.nothing"))
        return 1
    said = ctx.t("clip.copied", lines=text.count("\n") + (0 if text.endswith("\n") else 1), chars=len(text))

    def result(done, emit):
        if done:
            ctx.session.screen(said + "\n")
            return 0
        if not ctx.session.colour:            # not a terminal at the other end (a pipe)
            ctx.session.screen(ctx.t("clip.no_terminal") + "\n")
            return 1
        if len(text) > OSC52_MAX:
            ctx.session.screen(ctx.t("clip.too_big", chars=len(text)) + "\n")
            return 1
        ctx.session.raw(osc52(text))
        ctx.session.screen(said + "\n")
        return 0

    write = getattr(ctx.host, "clipboard_write", None)
    done = write(text) if write else None
    return Later(ctx, done, result)


@command("paste", group="text", usage="paste", aliases=("pbpaste",))
def paste(ctx, args):
    read = getattr(ctx.host, "clipboard_read", None)
    got = read() if read else None

    def result(text, emit):
        if text is None:
            ctx.session.screen(ctx.t("clip.cant_read") + "\n")
            return 1
        emit(text if text.endswith("\n") or not text else text + "\n")
        return 0

    return Later(ctx, got, result)
