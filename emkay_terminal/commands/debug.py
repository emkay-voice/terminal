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


def report(ctx, keep_said=False) -> str:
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
    return redact("\n".join(out) + "\n", keep_said=keep_said)
