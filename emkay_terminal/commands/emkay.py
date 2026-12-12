"""`emkay …` – Emkay's own: status, skills, diff, reset, export."""
import io
import os
import zipfile

from .. import __version__, style
from . import UsageError, command

SUB = ("status", "skills", "diff", "reset", "export")


@command("emkay", group="emkay", usage="emkay status | skills | diff [what] | reset [what] | export <skill>")
def emkay(ctx, args):
    if not args:
        args = ["status"]
    sub, rest = args[0], args[1:]
    fn = {"status": _status, "skills": _skills, "diff": _diff, "reset": _reset, "export": _export}.get(sub)
    if not fn:
        raise UsageError(sub)
    return fn(ctx, rest)


def _status(ctx, args):
    t = ctx.t
    rows = list(ctx.host.status())
    rows.append(("st.terminal", __version__))
    changes = ctx.session.overlay.entries() if ctx.session.overlay else []
    rows.append(("st.changes", str(len(changes))))
    width = max(len(t(k)) for k, _ in rows) + 2
    for key, value in rows:
        ctx.out(f"  {style.DIM}{t(key).ljust(width)}{style.OFF}{value}\n" if ctx.tty else f"{t(key)}: {value}\n")
    return 0


def _skills(ctx, args):
    sub = args[0] if args else "list"
    if sub != "list":
        if hasattr(ctx.host, "skills_command"):
            return ctx.host.skills_command(ctx, args)
        ctx.err(ctx.t("not_here", what=f"emkay skills {sub}"))
        return 1
    ctx.fs.forget()
    for skill_id, folder in ctx.fs.skills().items():
        own = ctx.session.overlay.owner(folder) if ctx.session.overlay else None
        version = own[1] if own else ""
        ctx.out(f"{skill_id}  {style.DIM}{version}{style.OFF}\n" if ctx.tty else f"{skill_id}\t{version}\n")
    return 0


def _what(ctx, args):
    """`emkay diff ovos-skill-hygge.emkay-voice` – a skill id becomes its package."""
    if not args:
        return None
    what = args[0]
    folder = ctx.fs.skills().get(what)
    if folder and ctx.session.overlay:
        own = ctx.session.overlay.owner(folder)
        if own:
            return own[0]
    if what.startswith(("/", "~", ".")) or "/" in what:
        real = ctx.fs.real(what)
        own = ctx.session.overlay.owner(real) if (real and ctx.session.overlay) else None
        if own:
            return own[3]
    return what


def _diff(ctx, args):
    text = ctx.session.overlay.diff(_what(ctx, args))
    if not text:
        ctx.out(ctx.t("overlay_none") + "\n")
        return 0
    for line in text.splitlines():
        if ctx.tty and line.startswith("+") and not line.startswith("+++"):
            line = f"{style.OK}{line}{style.OFF}"
        elif ctx.tty and line.startswith("-") and not line.startswith("---"):
            line = f"{style.BAD}{line}{style.OFF}"
        ctx.out(line + "\n")
    return 0


def _reset(ctx, args):
    n = ctx.session.overlay.reset(_what(ctx, args))
    ctx.out(ctx.t("reset_done", n=n) + "\n")
    return 0


def _export(ctx, args):
    if not args:
        raise UsageError("skill")
    skill_id = args[0]
    folder = ctx.fs.skills().get(skill_id)
    if not folder:
        ctx.err(ctx.t("no_skill", skill=skill_id))
        return 1
    own = ctx.session.overlay.owner(folder) if ctx.session.overlay else None
    name = f"{own[0]}-{own[1]}" if own else skill_id
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                if f.endswith(".pyc"):
                    continue
                full = os.path.join(root, f)
                z.write(full, os.path.join(name, os.path.relpath(full, folder)))
    out = os.path.join(ctx.fs.home, "export", f"{name}.zip")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(buf.getvalue())
    ctx.out(ctx.t("export_done", path=ctx.fs.show(out)) + "\n")
    return 0
