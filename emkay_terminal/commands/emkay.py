"""`emkay …` – Emkay's own: status, skills, diff, reset, export."""
import io
import os
import zipfile

from .. import __version__, style
from . import UsageError, command, options, skill_ids

SUB = ("status", "skills", "diff", "reset", "export")


def _complete(session, args, word):
    """emkay <Tab>, emkay skills <Tab>, emkay skills reload <Tab>."""
    if not args:
        return [w for w in ("status", "skills", "diff", "reset", "export", "debug", "replay") if w.startswith(word)]
    if args == ["skills"]:
        return [w for w in ("list", "load", "reload", "enable", "disable") if w.startswith(word)]
    if args[0] in ("export", "diff", "reset") or (args[0] == "skills" and args[1:2] in (["reload"], ["enable"], ["disable"])):
        return skill_ids(session, args, word)
    return None


@command("emkay", group="emkay", complete=_complete, usage="emkay status | debug [--all] [--xray [-n N]] [--trace <file>] | replay [-n N] | skills [list|load <folder>|reload <skill>|enable|disable] | diff [what] | reset [what] | export <skill>")
def emkay(ctx, args):
    if not args:
        args = ["status"]
    sub, rest = args[0], args[1:]
    fn = {"status": _status, "skills": _skills, "diff": _diff, "reset": _reset, "export": _export,
          "debug": _debug, "replay": _replay}.get(sub)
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


def _loaded(result, emit, ctx):
    """What came of loading a skill: ok, how long, its intents – or why not."""
    if result is None:
        emit(ctx.t("not_here", what="emkay skills load") + "\n")
        return 1
    ok = result.get("ok")
    if ok:
        emit(ctx.t("skill_loaded", skill=result.get("skill_id", "?"), seconds=result.get("seconds", "?"),
                   n=len(result.get("intents") or [])) + "\n")
    for p in result.get("problems") or []:
        emit(f"  {style.BAD if ctx.tty else ''}✗{style.OFF if ctx.tty else ''} {p}\n")
    if not ok and not result.get("problems"):
        emit(ctx.t("skill_not_loaded") + "\n")
    return 0 if ok else 1


def _skills(ctx, args):
    from . import Later
    sub = args[0] if args else "list"
    rest = args[1:]
    if sub in ("load", "reload"):
        if not rest:
            raise UsageError("skill|folder")
        what = rest[0]
        # a folder: load the skill from it (as Emkay Code does); else a skill id
        if what not in ctx.fs.skills() and ctx.fs.exists(what) and ctx.fs.isdir(what):
            fn = getattr(ctx.host, "load_skill", None)
            work = fn(ctx.fs.real(what)) if fn else None
        else:
            if what not in ctx.fs.skills():
                ctx.err(ctx.t("no_skill", skill=what))
                return 1
            fn = getattr(ctx.host, "reload_skill", None)
            work = fn(what) if fn else None
        ctx.fs.forget()
        return Later(ctx, work, lambda r, emit: _loaded(r, emit, ctx))
    if sub in ("enable", "disable"):
        if not rest:
            raise UsageError("skill")
        bus = ctx.host.bus()
        if bus is None:
            ctx.err(ctx.t("no_bus"))
            return 1
        for sid in rest:
            bus.send("skillmanager.activate" if sub == "enable" else "skillmanager.deactivate", {"skill": sid})
            ctx.out(ctx.t("skill_" + sub + "d", skill=sid) + "\n")
        return 0
    if sub != "list":
        raise UsageError(sub)
    from . import Steps
    ctx.fs.forget()

    def steps():
        versions = ctx.host.skill_versions() if hasattr(ctx.host, "skill_versions") else {}
        yield None
        for skill_id in ctx.fs.skills():
            version = versions.get(skill_id, "")
            yield f"{skill_id}  {style.DIM}{version}{style.OFF}\n" if ctx.tty else f"{skill_id}\t{version}\n"
    return Steps(ctx, steps())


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
    # in an editor (Emkay Code), the skill can go straight into the workspace as a folder
    fn = getattr(ctx.host, "export", None)
    if fn and fn(name, buf.getvalue()):
        ctx.out(ctx.t("export_workspace", name=name) + "\n")
    return 0


def _debug(ctx, args):
    """emkay debug [--all] [--xray [-n N]] [--trace <file>] (#23, #64)."""
    from .debug import redact, report, trace
    opts, _ = options(args, flags="ax", values="nt", long={"all": "a", "xray": "x", "trace": "t"})
    keep = bool(opts.get("a"))
    try:
        n = int(opts.get("n") or 5)
    except ValueError:
        raise UsageError("-n")
    xray = n if (opts.get("x") or "n" in opts or opts.get("t")) else 0
    if xray:
        from .xray import recorder
        recorder(ctx)
    ctx.out(report(ctx, keep_said=keep, xray=xray))
    if opts.get("t"):
        ctx.fs.write_text(opts["t"], _clean_trace(trace(ctx, n), keep))
        ctx.err(ctx.t("debug.trace_saved", file=opts["t"]) + "\n")
    ctx.err(ctx.t("debug.kept_said") if keep else ctx.t("debug.removed"))
    return 0


def _replay(ctx, args):
    """emkay replay [-n N] (terminal#63): the last questions as a script – `emkay replay > repro.sh`,
    then `sh repro.sh` asks them again with xray, here or on someone else's Emkay."""
    import time
    from .xray import recorder
    opts, _ = options(args, values="n")
    try:
        n = int(opts.get("n") or 5)
    except ValueError:
        raise UsageError("-n")
    rec = recorder(ctx)
    turns = [tu for tu in (rec.turns if rec else []) if tu.text][-n:]
    if not turns:
        ctx.err(ctx.t("debug.xray_none") + "\n")
        return 1
    q = lambda s: '"' + "".join("\\" + c if c in '"\\$`' else c for c in s) + '"'
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(turns[0].t0))
    out = ["#!/bin/sh", f"# {ctx.t('replay.head', when=when)}", f"# {ctx.t('replay.how')}"]
    out += [f"xray {q(tu.text)}" for tu in turns]
    ctx.out("\n".join(out) + "\n")
    return 0


def _clean_trace(text, keep_said):
    """A trace to attach: keys, e-mails and IP addresses out of every value, and – unless
    --all – what was said and answered blanked too. Cleaned value by value, so it stays JSON."""
    import json
    from .debug import redact
    said = ("utterances", "utterance", "answer", "phrase", "transcription", "text")

    def walk(v, key=""):
        if isinstance(v, dict):
            return {k: ("[…]" if not keep_said and k in said else walk(x, k)) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, key) for x in v]
        if isinstance(v, str):
            return redact(f"{key}: {v}", keep_said=True)[len(key) + 2:] if key else redact(v, keep_said=True)
        return v

    turns = walk(json.loads(text))
    if not keep_said:
        for tu in turns:
            for st in tu.get("steps", []):
                if st.get("kind") in ("speak", "query"):
                    st["line"] = "[…]"
    return json.dumps(turns, ensure_ascii=False, indent=1) + "\n"
