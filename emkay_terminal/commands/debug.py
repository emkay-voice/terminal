"""emkay debug (terminal#23): everything someone helping needs, in one go.

Made to be piped: `emkay debug | clip`, `emkay debug | issue`. Before anything
can leave the machine, what could be private is taken out: what people said to
Emkay and what it said back (unless --all), keys and passwords in settings,
e-mail addresses and IP addresses.
"""
import re

from .. import __version__

_SAID = re.compile(r"(?i)(\b(?:utterances?|transcriptions?|heard|speak|said)\b['\"]?\s*[:=]\s*)"
                   r"(\[[^\]]*\]|'[^']*'|\"[^\"]*\"|.+$)", re.M)
_KEYS = re.compile(r"(?i)((?:token|password|passwd|secret|api[_-]?key|client[_-]?secret|auth|\bkey)['\"]?\s*[:=]\s*)"
                   r"('[^']*'|\"[^\"]*\"|\S+)")
_MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def redact(text: str, keep_said: bool = False) -> str:
    """Take out what shouldn't leave the machine without a thought."""
    if not keep_said:
        text = _SAID.sub(r"\1[…]", text)
    text = _KEYS.sub(r"\1[…]", text)
    text = _MAIL.sub("[e-mail]", text)
    return _IP.sub("[ip]", text)


def xray_lines(ctx, n, keep_said=False):
    """The last n questions from xray (#36): who took each one, how, and how long it took.
    What was said is shown as […] unless keep_said – what Emkay said back is never in it."""
    from .xray import _verdict
    rec = getattr(ctx.session, "xray", None)
    turns = [tu for tu in (rec.turns if rec else []) if tu.text][-n:]
    if not turns:
        return [ctx.t("debug.xray_none")]
    out = []
    for tu in turns:
        v = _verdict(tu)
        said = f"“{tu.text}”" if keep_said else "“[…]”"
        how = next((line for _, kind, line in tu.steps if kind in ("intent", "query", "fallback")), "")
        took = ((tu.end or (tu.t0 + (tu.steps[-1][0] if tu.steps else 0))) - tu.t0)
        errs = [line for _, kind, line in tu.steps if kind == "error"]
        row = f"- {said} {tu.lang or ''}".rstrip() + f" → {v['kind']}: {v['taker'] or '—'}"
        if how and not how.startswith(v["taker"] or "\0"):
            row += f" ({how})"
        elif how and "(" in how:
            row += " (" + how.split("(", 1)[1]
        row += f" · {took:.2f}s"
        if v.get("detail"):
            row += f" · {v['detail']}"
        out.append(row)
        out += [f"  ✗ {e}" for e in errs]
    return out


def trace(ctx, n):
    """The last n questions with every bus message, as JSON for a file to attach (--trace)."""
    import json
    rec = getattr(ctx.session, "xray", None)
    turns = [tu for tu in (rec.turns if rec else []) if tu.text][-n:]
    return json.dumps([{**tu.as_dict(), "messages": tu.msgs} for tu in turns], ensure_ascii=False, indent=1,
                      default=str) + "\n"


def report(ctx, keep_said=False, xray=0) -> str:
    t, out = ctx.t, [f"### Emkay debug ({__version__})"]
    for key, value in ctx.host.status():
        out.append(f"- {t(key)}: {value}")
    out.append(f"- emkay-terminal: {__version__}")
    dev = ctx.host.device() or {}
    if dev.get("platform"):
        out.append(f"- {t('debug.platform')}: {dev['platform']} · {dev.get('cores', '?')} cores")
    edited = {}
    for e in (ctx.session.overlay.entries() if ctx.session.overlay else []):
        edited.setdefault(e.get("package", "?"), []).append(e.get("path", "?"))
    out += ["", f"#### {t('debug.skills')}"]
    out += [f"- {sid}" for sid in sorted(ctx.fs.skills())] or ["-"]
    if edited:
        out += ["", f"#### {t('debug.edits')}"]
        out += [f"- {pkg}: " + ", ".join(sorted(paths)) for pkg, paths in sorted(edited.items())]
    errors = [l for l in (ctx.host.logs(800) or []) if re.search(r"\b(ERROR|CRITICAL|WARNING|Traceback)\b", l)][-25:]
    out += ["", f"#### {t('debug.errors')}", "```"] + (errors or [t("debug.no_errors")]) + ["```"]
    if xray:
        out += ["", f"#### {t('debug.xray')}"] + xray_lines(ctx, xray, keep_said=keep_said)
    return redact("\n".join(out) + "\n", keep_said=keep_said)
