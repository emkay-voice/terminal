"""From the terminal to the world (terminal#23): open, issue, discuss.

issue and discuss open GitHub's own "new issue" / "new discussion" page,
filled in with what was piped in. You read it and press Submit yourself, as
yourself – the terminal never posts anything and needs no token.
"""
import json
import os
import re
import time
import urllib.parse

from .. import __version__
from . import UsageError, command, options
from .clip import osc52

ORG = "emkay-voice"
HOME_REPO = "emkay-voice/emkay"
#: emkay-voice's discussions are the organisation's (emkay-voice/emkay is their source):
#: a new one is started there, or GitHub doesn't know the category
ORG_DISCUSSIONS = {HOME_REPO: f"https://github.com/orgs/{ORG}/discussions/new"}
#: GitHub only lists categories to signed-in users, so Emkay's come with the terminal
CATEGORIES = ["emkay-help", "emkay-home-help", "emkay-dev", "ideas", "show-and-tell", "smart-home",
              "store-skills", "teachers", "translations", "plugins-voices", "general", "polls", "announcements"]
#: GitHub turns away longer addresses; the rest goes on the clipboard
MAX_URL = 7000
CACHE = os.path.expanduser("~/.local/share/emkay-terminal/repos.json")
DAY = 24 * 3600


# -- where to go ------------------------------------------------------------------------

def _repos():
    """emkay-voice's repos (names), from GitHub's public API, kept for a day."""
    try:
        with open(CACHE, encoding="utf-8") as f:
            cached = json.load(f)
        if time.time() - cached.get("at", 0) < DAY:
            return cached["repos"]
    except (OSError, ValueError, KeyError):
        cached = None
    from .git import GitError, _get
    names = []
    try:
        for page in range(1, 6):
            got = _get(f"https://api.github.com/orgs/{ORG}/repos?per_page=100&page={page}&type=public")
            names += [r["name"] for r in got if not r.get("archived")]
            if len(got) < 100:
                break
    except (GitError, OSError, ValueError):
        return cached["repos"] if cached else []
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "repos": sorted(names)}, f)
    except OSError:
        pass
    return sorted(names)


_GH = re.compile(r"github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?].*)?$")


def _skill_repo(ctx, sid):
    """owner/repo for an installed skill: its .emkay-git clone, or its package's URLs."""
    folder = ctx.fs.skills().get(sid)
    if not folder:
        return None
    from .git import STATE
    d = folder
    for _ in range(3):
        state = os.path.join(d, STATE, "state.json")
        if os.path.isfile(state):
            try:
                with open(state, encoding="utf-8") as f:
                    s = json.load(f)
                return f"{s['owner']}/{s['repo']}"
            except (OSError, ValueError, KeyError):
                break
        d = os.path.dirname(d)
    from importlib import metadata
    top = os.path.basename(folder.rstrip(os.sep))
    for dist in metadata.packages_distributions().get(top, []):
        try:
            meta = metadata.metadata(dist)
        except metadata.PackageNotFoundError:
            continue
        for url in (meta.get_all("Project-URL") or []) + [meta.get("Home-page") or ""]:
            m = _GH.search(url.split(",")[-1].strip())
            if m:
                return f"{m.group(1)}/{m.group(2)}"
    return None


def _here(ctx):
    """The repo of where you stand: a git clone, or a skill's folder."""
    from .git import _root, _state
    root = _root(ctx.fs, ctx.fs.cwd)
    if root:
        try:
            s = _state(root)
            return f"{s['owner']}/{s['repo']}"
        except (OSError, ValueError, KeyError):
            pass
    cwd = ctx.fs.cwd.rstrip("/") + "/"
    skills = ctx.fs.SKILLS.rstrip("/") + "/"
    if cwd.startswith(skills):
        return _skill_repo(ctx, cwd[len(skills):].split("/")[0])
    return None


def _repo(ctx, given):
    """owner/repo from what was typed – owner/repo, a GitHub address, a skill id, an
    emkay-voice repo's name – or, with nothing, from where you stand."""
    if not given:
        return _here(ctx) or HOME_REPO
    m = _GH.search(given)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    if re.fullmatch(r"[\w.-]+/[\w.-]+", given):
        return given
    if given in ctx.fs.skills():
        found = _skill_repo(ctx, given)
        if found:
            return found
        raise LookupError(given)
    return f"{ORG}/{given}"


def _complete_where(session, args, word):
    if args and args[-1] == "-c":
        return [c for c in CATEGORIES if c.startswith(word)]
    names = set(_repos()) | set(session.fs.skills())
    return sorted(n for n in names if n.startswith(word))


# -- opening -----------------------------------------------------------------------------

def _open(ctx, url):
    """Open an address in a new tab; where that can't be done, show it to click."""
    opener = getattr(ctx.host, "open_url", None)
    if opener and opener(url):
        ctx.out(ctx.t("open.opened", url=url if len(url) < 120 else url[:117] + "…") + "\n")
    else:
        ctx.out(ctx.t("open.click") + "\n" + url + "\n")
    return 0


@command("open", group="net", usage="open <address|file>", aliases=("xdg-open",))
def open_(ctx, args):
    if not args:
        raise UsageError("address")
    what = args[0]
    if not re.match(r"[a-z]+://", what) and ctx.fs.exists(what):
        real = ctx.fs.real(ctx.fs.abs(what))
        return _open(ctx, "file://" + real)
    if not re.match(r"[a-z]+://", what):
        what = "https://" + what
    return _open(ctx, what)


def _with_body(ctx, base, fields, body):
    """base?fields&body=… – too long for an address, the start goes in and it all goes
    on the clipboard."""
    url = base + "?" + urllib.parse.urlencode({**fields, "body": body})
    if len(url) <= MAX_URL:
        return url, False
    short = body
    while short and len(base + "?" + urllib.parse.urlencode({**fields, "body": short})) > MAX_URL - 300:
        short = short[: int(len(short) * 0.8)]
    note = "\n\n" + ctx.t("share.paste_rest")
    write = getattr(ctx.host, "clipboard_write", None)
    if not (write and write(body)):
        ctx.session.raw(osc52(body))
    return base + "?" + urllib.parse.urlencode({**fields, "body": short.rstrip() + "\n```" + note}), True


def _body(ctx, piped):
    if not piped:
        return ""
    fence = "```"
    return f"{ctx.t('share.from_terminal', version=__version__)}\n\n{fence}\n{piped.rstrip()}\n{fence}\n"


def _go(ctx, args, kind):
    opts, rest = options(args, flags="l", values="c", long={"list": "l", "category": "c"})
    if opts.get("l"):
        return _list(ctx, kind)
    # issue "title" or issue repo "title": one word is a repo when it looks like one
    first = rest[0] if rest else None
    given = first if first and (len(rest) > 1 or "/" in first or first in ctx.fs.skills()
                                or first in _repos()) else None
    title = " ".join(rest[1:] if given else rest)
    try:
        repo = _repo(ctx, given)
    except LookupError:
        ctx.err(ctx.t("share.no_repo", skill=given))
        return 1
    body = _body(ctx, ctx.stdin)
    if kind == "issue":
        url, long = _with_body(ctx, f"https://github.com/{repo}/issues/new", {"title": title}, body)
    else:
        cat = opts.get("c") or ("emkay-home-help" if "home" in str(ctx.host.profile or "").lower() else "emkay-help")
        if repo != HOME_REPO and "c" not in opts:
            cat = "q-a"
        base = ORG_DISCUSSIONS.get(repo, f"https://github.com/{repo}/discussions/new")
        url, long = _with_body(ctx, base,
                               {"category": cat, "title": title}, body)
    ctx.out(ctx.t("share.where", where=repo) + "\n")
    if long:
        ctx.out(ctx.t("share.too_long") + "\n")
    return _open(ctx, url)


def _list(ctx, kind):
    t = ctx.t
    if kind == "discuss":
        ctx.out(t("share.list_discuss", repo=HOME_REPO) + "\n")
        for c in CATEGORIES:
            ctx.out(f"  {c}\n")
        return 0
    ctx.out(t("share.list_issue", here=_here(ctx) or HOME_REPO) + "\n")
    for name in _repos():
        ctx.out(f"  {ORG}/{name}\n")
    return 0


@command("issue", group="net", usage='issue [repo|skill] ["title"]  |  … | issue …  |  issue --list',
         complete=_complete_where)
def issue(ctx, args):
    return _go(ctx, args, "issue")


@command("discuss", group="net", usage='discuss [-c category] [repo] ["title"]  |  discuss --list',
         complete=_complete_where)
def discuss(ctx, args):
    return _go(ctx, args, "discuss")
