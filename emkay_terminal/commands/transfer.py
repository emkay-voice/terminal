"""download and upload (terminal#7): files between the terminal and the device you sit at.

In Emkay the browser does it – a download, and "choose file". The Host says
how (download(name, data), upload() -> [(name, data)]); where it has no way,
as on a real machine where the files are already there, the terminal says
where the file is and how to get it (scp over ssh).
"""
import os

from . import Later, UsageError, command, options
from .files import _human


@command("download", group="files", usage="download <file>…")
def download(ctx, args):
    _, paths = options(args)
    if not paths:
        raise UsageError("file")
    send = getattr(ctx.host, "download", None)
    status = 0
    for p in paths:
        if not ctx.fs.exists(p) or ctx.fs.isdir(p):
            ctx.err(ctx.t("no_such", cmd="download", path=p))
            status = 1
            continue
        data = ctx.fs.read_bytes(p)
        name = os.path.basename(ctx.fs.abs(p))
        if send and send(name, data):
            ctx.out(ctx.t("transfer.downloaded", name=name, size=_human(len(data))) + "\n")
            continue
        real = ctx.fs.real(ctx.fs.abs(p))
        if os.environ.get("SSH_CONNECTION"):
            host = os.environ["SSH_CONNECTION"].split()[2]
            ctx.out(ctx.t("transfer.scp", cmd=f"scp {os.environ.get('USER', 'user')}@{host}:{real} .") + "\n")
        else:
            ctx.out(ctx.t("transfer.here", path=real) + "\n")
    return status


@command("upload", group="files", usage="upload [folder]")
def upload(ctx, args):
    _, rest = options(args)
    folder = rest[0] if rest else "."
    if not ctx.fs.isdir(folder):
        ctx.err(ctx.t("no_such", cmd="upload", path=folder))
        return 1
    pick = getattr(ctx.host, "upload", None)
    if not pick:
        ctx.out(ctx.t("transfer.no_upload", path=ctx.fs.real(ctx.fs.abs(folder))) + "\n")
        return 1

    def save(files, emit):
        if not files:
            emit(ctx.t("transfer.none") + "\n")
            return 1
        for name, data in files:
            target = folder.rstrip("/") + "/" + os.path.basename(name)
            ctx.fs.write_bytes(target, bytes(data))
            emit(ctx.t("transfer.uploaded", name=os.path.basename(name), size=_human(len(data))) + "\n")
        return 0

    ctx.out(ctx.t("transfer.choose") + "\n")
    return Later(ctx, pick(), save)
