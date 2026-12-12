"""pastebin: put a log on paste.gg and get a link (terminal#43).

    emkay debug | pastebin            cleaned, sent, the link on the clipboard
    ologs -l error | pastebin -e 1d   gone again after a day (default 7 days)
    pastebin notes.txt                a file
    pastebin --list / --delete <link>

paste.gg because it needs no account, lets a web page send to it (CORS – the
terminal runs in the browser, where termbin's nc can't), expires pastes, and
gives an anonymous paste a key to delete it again. The text is cleaned first,
like issue does (debug.redact), and it asks before anything leaves.
"""
import json
import os
import time

from . import UsageError, command, options
from .debug import redact
from .system import _Confirm

API = "https://api.paste.gg/v1/pastes"
WEB = "https://paste.gg/p/anonymous/"
EXPIRE = {"1h": 3600, "1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
KEEP = os.path.join("~", ".local", "share", "emkay-terminal", "pastes.json")
MAX = 1_000_000     # characters; a log bigger than this is cut from the top (the end is what matters)


def _http(method, url, body=None, headers=None):
    """(status, parsed JSON or None): requests where there is one – in Emkay it goes through the
    browser – else urllib."""
    headers = {"User-Agent": "emkay-terminal", "Content-Type": "application/json", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    try:
        import requests
        r = requests.request(method, url, data=data, headers=headers, timeout=60)
        status, raw = r.status_code, r.content
    except ImportError:
        import urllib.error
        import urllib.request
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers, method=method),
                                        timeout=60) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def _kept_path(ctx):
    return os.path.join(ctx.fs.home, KEEP.split(os.sep, 1)[1])


def _kept(ctx):
    try:
        with open(_kept_path(ctx), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _keep(ctx, pastes):
    path = _kept_path(ctx)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    now = time.time()
    with open(path, "w", encoding="utf-8") as f:
        json.dump([p for p in pastes if not p.get("expires") or p["expires"] > now], f, indent=1)


def _id(link):
    return link.rstrip("/").rsplit("/", 1)[-1]


def send(ctx, text, expire):
    """Send it; returns the link, or None (said why)."""
    if len(text) > MAX:
        text = text[-MAX:]
    when = time.time() + EXPIRE[expire]
    body = {"name": "Emkay", "visibility": "unlisted",
            "expires": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when)),
            "files": [{"name": "emkay.txt", "content": {"format": "text", "value": text}}]}
    try:
        status, out = _http("POST", API, body)
    except Exception as e:     # no network, the browser stopped it
        ctx.session.screen(ctx.t("pastebin.failed", why=str(e)) + "\n")
        return None
    if status >= 300 or not out or out.get("status") != "success":
        why = (out or {}).get("message") or (out or {}).get("error") or f"HTTP {status}"
        ctx.session.screen(ctx.t("pastebin.failed", why=why) + "\n")
        return None
    res = out["result"]
    link = WEB + res["id"]
    _keep(ctx, _kept(ctx) + [{"link": link, "id": res["id"], "key": res.get("deletion_key"), "expires": when,
                              "made": time.time()}])
    return link


def _delete(ctx, link):
    pid = _id(link)
    found = next((p for p in _kept(ctx) if p["id"] == pid), None)
    if not found or not found.get("key"):
        ctx.err(ctx.t("pastebin.no_key", link=link))
        return 1
    status, out = _http("DELETE", f"{API}/{pid}", headers={"Authorization": f"Key {found['key']}"})
    if status >= 300:
        why = (out or {}).get("message") or f"HTTP {status}"
        ctx.err(ctx.t("pastebin.failed", why=why))
        return 1
    _keep(ctx, [p for p in _kept(ctx) if p["id"] != pid])
    ctx.out(ctx.t("pastebin.deleted", link=found["link"]) + "\n")
    return 0


def _list(ctx):
    pastes = [p for p in _kept(ctx) if not p.get("expires") or p["expires"] > time.time()]
    if not pastes:
        ctx.out(ctx.t("pastebin.none") + "\n")
        return 0
    for p in pastes:
        left = max(0, p["expires"] - time.time())
        ago = f"{int(left // 86400)}d" if left >= 86400 else f"{int(left // 3600)}h"
        ctx.out(f"{p['link']}  {ctx.t('pastebin.goes', left=ago)}\n")
    return 0


@command("pastebin", group="net", usage="pastebin [-e 1h|1d|7d|30d] [-y] [--raw] [file] | --list | --delete <link>")
def pastebin(ctx, args):
    opts, rest = options(args, flags="ylr", values="ed",
                         long={"yes": "y", "list": "l", "raw": "r", "expire": "e", "delete": "d"})
    if opts.get("l"):
        return _list(ctx)
    if opts.get("d"):
        return _delete(ctx, opts["d"])
    expire = opts.get("e") or "7d"
    if expire not in EXPIRE:
        raise UsageError(expire)
    if rest:
        if not ctx.fs.exists(rest[0]) or ctx.fs.isdir(rest[0]):
            ctx.err(ctx.t("no_such", cmd="pastebin", path=rest[0]))
            return 1
        text = ctx.fs.read_text(rest[0])
    else:
        text = ctx.stdin or ""
    if not text.strip():
        ctx.err(ctx.t("pastebin.nothing"))
        return 1
    clean = text if opts.get("r") else redact(text)
    lines = clean.count("\n") + (0 if clean.endswith("\n") else 1)
    taken = sum(clean.count(m) for m in ("[…]", "[e-mail]", "[ip]")) - sum(text.count(m) for m in ("[…]", "[e-mail]", "[ip]"))

    def go():
        link = send(ctx, clean, expire)
        if not link:
            return False
        ctx.session.screen(ctx.t("pastebin.sent", link=link, expire=expire) + "\n")
        if hasattr(ctx.host, "clipboard_write") and ctx.host.clipboard_write(link):
            ctx.session.screen(ctx.t("pastebin.on_clipboard") + "\n")
        return True

    what = ctx.t("pastebin.raw") if opts.get("r") else ctx.t("pastebin.cleaned", n=taken)
    if opts.get("y"):
        ctx.out(ctx.t("pastebin.what", lines=lines, what=what) + "\n")
        return 0 if go() else 1
    if not ctx.tty:
        ctx.err(ctx.t("pastebin.ask_yes"))
        return 1
    # what will be sent and the question together: a command that hands over to an App writes on the screen
    return _Confirm(ctx.t("pastebin.what", lines=lines, what=what) + "\r\n" + ctx.t("pastebin.ask"), go)
