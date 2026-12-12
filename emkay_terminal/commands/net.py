"""The net (terminal#9): curl wget ping ip/ifconfig.

In Emkay everything goes through the browser, so sites that don't allow it
(CORS) can't be fetched – the error says so. ping times an HTTPS request,
since a browser can't send real pings.
"""
import os
import time
import urllib.parse

from .. import style
from . import UsageError, command, options


def _fetch(url, head=False, timeout=30):
    """(status, headers dict, body bytes). Raises OSError with a short reason."""
    if "://" not in url:
        url = "https://" + url
    headers = {"User-Agent": "emkay-terminal"}
    try:
        import requests
        try:
            r = requests.request("HEAD" if head else "GET", url, headers=headers, timeout=timeout,
                                 allow_redirects=True)
        except Exception as e:                       # noqa: BLE001 – any network trouble
            raise OSError(str(e) or type(e).__name__)
        return r.status_code, dict(r.headers), b"" if head else r.content
    except ImportError:
        import urllib.error
        import urllib.request
        req = urllib.request.Request(url, headers=headers, method="HEAD" if head else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, dict(r.headers), b"" if head else r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), b"" if head else e.read()
        except (urllib.error.URLError, OSError) as e:
            raise OSError(str(getattr(e, "reason", e)))


def _name(url):
    path = urllib.parse.urlparse(url if "://" in url else "https://" + url).path
    return os.path.basename(path.rstrip("/")) or "index.html"


def _say_failed(ctx, cmd, url, why):
    ctx.err(ctx.t("net.failed", cmd=cmd, url=url, why=why))


@command("curl", group="net", usage="curl [-I] [-s] [-o file] [-O] url")
def curl(ctx, args):
    opts, rest = options(args, flags="IsOLf", values="o", long={"head": "I", "silent": "s", "output": "o",
                                                                   "remote-name": "O", "location": "L", "fail": "f"})
    if not rest:
        raise UsageError("url")
    url = rest[0]
    try:
        status, headers, body = _fetch(url, head=bool(opts.get("I")))
    except OSError as e:
        _say_failed(ctx, "curl", url, e)
        return 6
    if opts.get("I"):
        ctx.out(f"HTTP {status}\n" + "".join(f"{k}: {v}\n" for k, v in headers.items()))
        return 0
    if opts.get("f") and status >= 400:
        _say_failed(ctx, "curl", url, f"HTTP {status}")
        return 22
    target = opts.get("o") or (_name(url) if opts.get("O") else None)
    if target:
        ctx.fs.write_bytes(target, body)
        if not opts.get("s"):
            ctx.err(ctx.t("net.saved", path=target, size=len(body)))
        return 0
    ctx.out(body.decode("utf-8", "replace"))
    return 0


@command("wget", group="net", usage="wget [-O file] [-q] url")
def wget(ctx, args):
    opts, rest = options(args, flags="q", values="O", long={"output-document": "O", "quiet": "q"})
    if not rest:
        raise UsageError("url")
    url = rest[0]
    try:
        status, _, body = _fetch(url)
    except OSError as e:
        _say_failed(ctx, "wget", url, e)
        return 4
    if status >= 400:
        _say_failed(ctx, "wget", url, f"HTTP {status}")
        return 8
    target = opts.get("O") or _name(url)
    if target == "-":
        ctx.out(body.decode("utf-8", "replace"))
        return 0
    ctx.fs.write_bytes(target, body)
    if not opts.get("q"):
        ctx.out(ctx.t("net.saved", path=target, size=len(body)) + "\n")
    return 0


@command("ping", group="net", usage="ping [-c count] host")
def ping(ctx, args):
    opts, rest = options(args, values="c")
    if not rest:
        raise UsageError("host")
    host, count = rest[0], max(1, min(int(opts.get("c", 4)), 20))
    ctx.out(ctx.t("ping.start", host=host) + "\n")
    times, ok = [], 0
    for i in range(count):
        t0 = time.monotonic()
        try:
            _fetch(host, head=True, timeout=10)
            ms = (time.monotonic() - t0) * 1000
            times.append(ms)
            ok += 1
            ctx.out(ctx.t("ping.reply", host=host, n=i + 1, ms=f"{ms:.0f}") + "\n")
        except OSError as e:
            ctx.out(ctx.t("ping.lost", host=host, n=i + 1, why=e) + "\n")
    lost = 100 * (count - ok) // count
    summary = ctx.t("ping.summary", sent=count, got=ok, lost=lost)
    if times:
        summary += f"  min/avg/max {min(times):.0f}/{sum(times) / len(times):.0f}/{max(times):.0f} ms"
    ctx.out(summary + "\n")
    return 0 if ok else 1


@command("ip", group="net", usage="ip [a]", aliases=("ifconfig",))
def ip(ctx, args):
    dev = ctx.host.device() or {}
    a, ok, bad, o = (style.ACCENT, style.OK, style.BAD, style.OFF) if ctx.tty else ("",) * 4
    online = dev.get("online")
    if online is None:
        try:
            _fetch("https://api.github.com", head=True, timeout=5)
            online = True
        except OSError:
            online = False
    state = f"{ok}{ctx.t('ip.online')}{o}" if online else f"{bad}{ctx.t('ip.offline')}{o}"
    ctx.out(f"{a}{ctx.t('ip.internet')}{o}  {state}\n")
    for key in ("connection", "addresses"):
        if dev.get(key):
            value = dev[key] if isinstance(dev[key], str) else ", ".join(dev[key])
            ctx.out(f"{a}{ctx.t('ip.' + key)}{o}  {value}\n")
    if not dev.get("addresses"):
        ctx.out(f"{style.DIM if ctx.tty else ''}{ctx.t('ip.browser')}{o}\n")
    return 0
