"""mount (terminal#7): My folder – a folder from the device you sit at, under /mnt.

In Emkay the browser lets you choose a folder (Chrome and Edge can), and it
shows up as /mnt/<its name>: ls, cat, nano, cp, git clone into it – what you
change is written back to the real folder. The Host does it
(mount_folder() -> the path, or None). On a real machine your folders are
already there, so mount only says so.
"""
from . import Later, command


@command("mount", group="files", usage="mount", aliases=("myfolder",))
def mount(ctx, args):
    pick = getattr(ctx.host, "mount_folder", None)
    if not pick:
        mounted = getattr(ctx.host, "mounts", lambda: [])()
        for path in mounted:
            ctx.out(path + "\n")
        if not mounted:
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
