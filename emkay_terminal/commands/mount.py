"""mount, umount and myfolder (terminal#7, #52).

`mount` lists what is mounted, as on Linux. In Emkay that is ~/.config and
~/.local (kept in the browser's storage), /tmp (in memory) and the folders
from your computer under /mnt. `mount -p` (or `myfolder`) lets you choose a
folder on your computer: it shows up as /mnt/<its name>, and what you change
there is written back to the real folder (Chrome and Edge can). `umount`
takes such a folder away again. The Host does it: mounts(), mount_folder()
-> the path or None, unmount(path) -> True/False/None.
"""
from .. import style
from . import Later, UsageError, command, options


def _pick(ctx):
    pick = getattr(ctx.host, "mount_folder", None)
    if not pick:
        ctx.out(ctx.t("mount.here") + "\n")
        return 0

    def done(path, emit):
        if not path:
            emit(ctx.t("mount.none") + "\n")
            return 1
        emit(ctx.t("mount.done", path=path) + "\n")
        return 0

    ctx.out(ctx.t("mount.choose") + "\n")
    return Later(ctx, pick(), done)


@command("mount", group="files", usage="mount [-p]")
def mount(ctx, args):
    opts, rest = options(args, flags="p", long={"pick": "p"})
    if opts.get("p"):
        return _pick(ctx)
    if rest:
        raise UsageError(rest[0])
    d, o = (style.DIM, style.OFF) if ctx.tty else ("", "")
    for m in ctx.host.mounts():
        note = f"  {d}– {m['note']}{o}" if m.get("note") else ""
        ctx.out(f"{m.get('source', 'none')} on {m['path']} type {m.get('type', '?')} ({m.get('options', 'rw')}){note}\n")
    return 0


@command("myfolder", group="files")
def myfolder(ctx, args):
    return _pick(ctx)


@command("umount", group="files", usage="umount <folder>", aliases=("unmount",))
def umount(ctx, args):
    if len(args) != 1:
        raise UsageError("folder")
    path = ctx.fs.abs(args[0]).rstrip("/") or "/"

    def said(done, emit):
        if done is None:
            emit(ctx.t("umount.here", path=path) + "\n")
            return 1
        if not done:
            emit(ctx.t("umount.not", path=path) + "\n")
            return 1
        emit(ctx.t("umount.done", path=path) + "\n")
        return 0
    done = ctx.host.unmount(path)
    import inspect
    if inspect.isawaitable(done):    # Emkay: what was changed goes to the real folder first
        return Later(ctx, done, said)
    return said(done, ctx.err if not done else ctx.out)
