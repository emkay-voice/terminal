"""git over GitHub's API (terminal#14): clone, status, diff, pull, log.

A browser can't speak git to github.com (no CORS on the git protocol), so
this works like Emkay's *From GitHub*: GitHub's API says which commit and
which files, and the files come from raw.githubusercontent.com. A clone is
a working copy without history; `.emkay-git/state.json` keeps the owner,
repo, branch, commit and each file's git blob hash, so status and diff are
exact and pull knows what was changed on which side.

On a real machine there is real git in the shell – this is the browser's.
"""
import hashlib
import json
import os
import re
import time

from .. import style
from . import UsageError, command, options

API = "https://api.github.com/repos/{owner}/{repo}"
RAW = "https://raw.githubusercontent.com/{owner}/{repo}/{sha}/{path}"
STATE = ".emkay-git"
#: no more than this is fetched (a skill is small)
MAX_FILES, MAX_BYTES = 5000, 50_000_000
SPEC = re.compile(r"^(?:https?://)?(?:www\.)?(?:github\.com[/:])?(?P<owner>[A-Za-z0-9-]{1,39})/"
                  r"(?P<repo>[A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$")


#: seconds to wait before asking again, each time a server answers 5xx
WAITS = (2, 5, 15, 30)


class GitError(RuntimeError):
    pass


def _ask(url: str):
    """(status, body) of a URL. requests where there is one (in Emkay it goes
    through the browser and its network log), else urllib."""
    headers = {"User-Agent": "emkay-terminal", "Accept": "application/vnd.github+json"}
    try:
        import requests
        r = requests.get(url, headers=headers, timeout=60)
        status, body = r.status_code, r.content
    except ImportError:
        import urllib.error
        import urllib.request
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                status, body = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read()
    return status, body


def _get(url: str, raw: bool = False):
    """GET a URL: JSON (the API) or bytes (raw). GitHub's file server now and
    then answers 503 for a single file, and a repo is fetched file by file: so
    a server error is asked again, after each of WAITS."""
    for wait in (*WAITS, None):
        status, body = _ask(url)
        if status < 500 or wait is None:
            break
        time.sleep(wait)
    if status == 403 and b"rate limit" in body.lower():
        raise GitError("rate")
    if status == 404:
        raise GitError("404")
    if status >= 400:
        raise GitError(f"HTTP {status}")
    return body if raw else json.loads(body)


def blob_sha(data: bytes) -> str:
    """git's own hash of a file's content."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _tree(owner, repo, ref):
    """(branch, commit sha, {path: blob sha}) of a ref (None: the default branch)."""
    if not ref:
        ref = _get(API.format(owner=owner, repo=repo))["default_branch"]
    commit = _get(API.format(owner=owner, repo=repo) + f"/commits/{ref}")["sha"]
    tree = _get(API.format(owner=owner, repo=repo) + f"/git/trees/{commit}?recursive=1")
    files = {e["path"]: e["sha"] for e in tree.get("tree", []) if e.get("type") == "blob"}
    if len(files) > MAX_FILES:
        raise GitError("too big")
    return ref, commit, files


def _fetch(owner, repo, sha, path) -> bytes:
    return _get(RAW.format(owner=owner, repo=repo, sha=sha, path="/".join(map(_quote, path.split("/")))), raw=True)


def _quote(part):
    from urllib.parse import quote
    return quote(part)


# -- the working copy --------------------------------------------------------------------

def _root(fs, start):
    """The working copy a folder is in (the folder with .emkay-git), or None."""
    v = fs.abs(start)
    while True:
        real = fs.real(v)
        if real and os.path.isfile(os.path.join(real, STATE, "state.json")):
            return real
        if v in ("/", ""):
            return None
        v = os.path.dirname(v)


def _state(root):
    with open(os.path.join(root, STATE, "state.json"), encoding="utf-8") as f:
        return json.load(f)


def _save_state(root, state):
    os.makedirs(os.path.join(root, STATE), exist_ok=True)
    with open(os.path.join(root, STATE, "state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)


def _local(root):
    """{path: blob sha} of the files in the working copy now."""
    out = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (STATE, ".git", "__pycache__")]
        for f in files:
            if f.endswith((".pyc", ".remote")):
                continue
            full = os.path.join(folder, f)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, root).replace(os.sep, "/")] = blob_sha(fh.read())
    return out


def changes(root):
    """(modified, added, deleted) paths since the clone or the last pull."""
    known, now = _state(root)["files"], _local(root)
    modified = sorted(p for p in now if p in known and now[p] != known[p])
    added = sorted(p for p in now if p not in known)
    deleted = sorted(p for p in known if p not in now)
    return modified, added, deleted


# -- the commands -------------------------------------------------------------------------

def _need_root(ctx):
    root = _root(ctx.fs, ".")
    if not root:
        ctx.err(ctx.t("git.not_repo"))
    return root


def _error(ctx, e):
    msg = str(e)
    ctx.err(ctx.t({"rate": "git.rate", "404": "git.not_found", "too big": "git.too_big"}.get(msg, "git.failed"), why=msg))
    return 1


def _complete(session, args, word):
    """git <Tab>, and git clone github.com/emkay-voice/<Tab> with emkay-voice's repos."""
    if not args:
        return [w for w in ("clone", "status", "diff", "pull", "log", "remote", "branch") if w.startswith(word)]
    if args == ["clone"]:
        from .share import ORG, _repos
        for prefix in (f"github.com/{ORG}/", f"https://github.com/{ORG}/"):
            if word.startswith(prefix):
                return [prefix + n for n in _repos() if (prefix + n).startswith(word)]
        if (f"github.com/{ORG}/").startswith(word):
            return [f"github.com/{ORG}/"]
    return None


@command("git", group="git", complete=_complete, usage="git clone <github.com/owner/repo> [folder] | status | diff [file] | pull | log [-n N] | remote -v | branch")
def git(ctx, args):
    if not args:
        raise UsageError("clone|status|diff|pull|log")
    sub, rest = args[0], args[1:]
    fn = {"clone": _clone, "status": _status, "diff": _diff, "pull": _pull, "log": _log,
          "remote": _remote, "branch": _branch}.get(sub)
    if not fn:
        if sub in ("commit", "push", "add", "checkout", "merge", "rebase", "fetch", "init"):
            ctx.err(ctx.t("git.not_yet", what=f"git {sub}"))
            ctx.err(f"propose – {ctx.t('cmd.propose')}")
            return 1
        raise UsageError(sub)
    try:
        return fn(ctx, rest)
    except GitError as e:
        return _error(ctx, e)


def _clone(ctx, args):
    opts, rest = options(args, values="b", long={"branch": "b"})
    if not rest:
        raise UsageError("github.com/owner/repo")
    m = SPEC.match(rest[0])
    if not m:
        ctx.err(ctx.t("git.only_github", url=rest[0]))
        return 1
    owner, repo = m["owner"], m["repo"]
    target = rest[1] if len(rest) > 1 else repo
    if ctx.fs.exists(target) and ctx.fs.listdir(target):
        ctx.err(ctx.t("exists", cmd="git clone", path=target))
        return 1
    branch, sha, files = _tree(owner, repo, opts.get("b"))
    root = ctx.fs.real(target)
    os.makedirs(root, exist_ok=True)
    total = 0
    for path in sorted(files):
        data = _fetch(owner, repo, sha, path)
        total += len(data)
        if total > MAX_BYTES:
            raise GitError("too big")
        full = os.path.join(root, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
    _save_state(root, {"owner": owner, "repo": repo, "branch": branch, "sha": sha, "files": files})
    ctx.out(ctx.t("git.cloned", repo=f"{owner}/{repo}", n=len(files), branch=branch, sha=sha[:7], path=target) + "\n")
    return 0


def _status(ctx, args):
    root = _need_root(ctx)
    if not root:
        return 128
    st = _state(root)
    modified, added, deleted = changes(root)
    ctx.out(ctx.t("git.on", branch=st["branch"], sha=st["sha"][:7], repo=f"{st['owner']}/{st['repo']}") + "\n")
    if not (modified or added or deleted):
        ctx.out(ctx.t("git.clean") + "\n")
        return 0
    ok, bad, warn, o = (style.OK, style.BAD, style.WARN, style.OFF) if ctx.tty else ("", "", "", "")
    for p in modified:
        ctx.out(f"  {warn}{ctx.t('git.modified')}:{o} {p}\n")
    for p in added:
        ctx.out(f"  {ok}{ctx.t('git.new')}:{o} {p}\n")
    for p in deleted:
        ctx.out(f"  {bad}{ctx.t('git.deleted')}:{o} {p}\n")
    return 0


def _diff(ctx, args):
    import difflib
    root = _need_root(ctx)
    if not root:
        return 128
    st = _state(root)
    modified, added, deleted = changes(root)
    want = {os.path.relpath(ctx.fs.real(a), root).replace(os.sep, "/") for a in args} if args else None
    for p in modified + added + deleted:
        if want and p not in want:
            continue
        before = b"" if p in added else _fetch(st["owner"], st["repo"], st["sha"], p)
        full = os.path.join(root, *p.split("/"))
        after = b"" if p in deleted else open(full, "rb").read()
        if b"\0" in before[:1024] or b"\0" in after[:1024]:
            ctx.out(f"Binary file {p} differs\n")
            continue
        lines = difflib.unified_diff(before.decode("utf-8", "replace").splitlines(True),
                                     after.decode("utf-8", "replace").splitlines(True), f"a/{p}", f"b/{p}")
        for line in lines:
            line = line if line.endswith("\n") else line + "\n"
            if ctx.tty and line.startswith("+") and not line.startswith("+++"):
                line = f"{style.OK}{line[:-1]}{style.OFF}\n"
            elif ctx.tty and line.startswith("-") and not line.startswith("---"):
                line = f"{style.BAD}{line[:-1]}{style.OFF}\n"
            ctx.out(line)
    return 0


def _pull(ctx, args):
    root = _need_root(ctx)
    if not root:
        return 128
    st = _state(root)
    branch, sha, remote = _tree(st["owner"], st["repo"], st["branch"])
    if sha == st["sha"]:
        ctx.out(ctx.t("git.up_to_date") + "\n")
        return 0
    known, local = st["files"], _local(root)
    updated, conflicts, removed = 0, [], 0
    for path, blob in remote.items():
        if known.get(path) == blob:
            continue                                   # not changed on GitHub
        full = os.path.join(root, *path.split("/"))
        mine_changed = path in local and local[path] != known.get(path)
        data = _fetch(st["owner"], st["repo"], sha, path)
        if mine_changed and local[path] != blob:
            with open(full + ".remote", "wb") as f:     # changed on both sides: mine stays
                f.write(data)
            conflicts.append(path)
            continue
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
        updated += 1
    for path in known:
        if path not in remote and local.get(path) == known[path]:
            os.remove(os.path.join(root, *path.split("/")))
            removed += 1
    _save_state(root, dict(st, sha=sha, files={p: (known.get(p) if p in conflicts else b) for p, b in remote.items()}))
    ctx.out(ctx.t("git.pulled", old=st["sha"][:7], new=sha[:7], n=updated, removed=removed) + "\n")
    for p in conflicts:
        ctx.out(ctx.t("git.conflict", path=p) + "\n")
    return 1 if conflicts else 0


def _log(ctx, args):
    opts, _ = options(args, values="n", long={"max-count": "n"})
    root = _need_root(ctx)
    if not root:
        return 128
    st = _state(root)
    n = int(opts.get("n", 10))
    commits = _get(API.format(owner=st["owner"], repo=st["repo"]) + f"/commits?sha={st['branch']}&per_page={n}")
    a, d, o = (style.WARN, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    for c in commits:
        msg = (c.get("commit", {}).get("message") or "").splitlines()[0]
        who = c.get("commit", {}).get("author", {}).get("name", "")
        when = (c.get("commit", {}).get("author", {}).get("date") or "")[:10]
        mark = " ←" if c["sha"] == st["sha"] else ""
        ctx.out(f"{a}{c['sha'][:7]}{o} {msg} {d}({who}, {when}){o}{mark}\n")
    return 0


def _remote(ctx, args):
    root = _need_root(ctx)
    if not root:
        return 128
    st = _state(root)
    ctx.out(f"origin\thttps://github.com/{st['owner']}/{st['repo']}\n")
    return 0


def _branch(ctx, args):
    root = _need_root(ctx)
    if not root:
        return 128
    ctx.out(f"* {_state(root)['branch']}\n")
    return 0


# -- propose: from a change here to a pull request, on GitHub's own pages ----

def _complete_propose(session, args, word):
    root = _root(session.fs, ".")
    return sorted(p for p in sum(changes(root), []) if p.startswith(word)) if root else []


@command("propose", group="git", usage="propose [file] [--to you:branch]", complete=_complete_propose)
def propose(ctx, args):
    """Open GitHub's own editor on a file you changed, with your version on the clipboard.

    You press Propose changes yourself, as yourself, and GitHub makes the fork, the branch and
    the pull request – so no token, and nothing is sent from here."""
    opts, rest = options(args, values="t", long={"to": "t"})
    root = _need_root(ctx)
    if not root:
        return 128
    st = _state(root)
    modified, added, deleted = changes(root)
    every = modified + added + deleted
    if rest:
        given = rest[0]
        real = os.path.relpath(ctx.fs.real(ctx.fs.abs(given)) or root, root).replace(os.sep, "/")
        path = given if given in every else real
    else:
        path = every[0] if len(every) == 1 else None
    if path not in every:
        if every and not rest:
            ctx.out(ctx.t("propose.pick") + "\n" + "".join(f"  {p}\n" for p in every))
        else:
            ctx.err(ctx.t("propose.nothing"))
        return 1
    owner, branch = st["owner"], st["branch"]
    if "t" in opts:                                    # a second file: into the branch GitHub made for the first
        owner, _, branch = opts["t"].partition(":")
        if not owner or not branch:
            raise UsageError(opts["t"])
    else:
        try:
            now = _tree(owner, st["repo"], branch)[2].get(path)
        except GitError as e:
            return _error(ctx, e)
        if now != st["files"].get(path):               # the whole file is pasted: it would undo theirs
            ctx.err(ctx.t("propose.stale", path=path))
            return 1
    from urllib.parse import quote, urlencode

    from .clip import osc52
    from .share import MAX_URL, _open
    base = f"https://github.com/{owner}/{st['repo']}"
    where = f"{quote(branch)}/{_quote(path)}"
    ctx.out(f"→ {owner}/{st['repo']} · {branch} · {path}\n")
    if path in deleted:
        url = f"{base}/delete/{where}"
    else:
        with open(os.path.join(root, *path.split("/")), "rb") as f:
            data = f.read()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text:
            ctx.err(ctx.t("propose.binary", path=path))
            return 1
        url = f"{base}/edit/{where}"
        paste = True
        if path in added:                              # a new file can come along in the address
            url = f"{base}/new/{quote(branch)}?" + urlencode({"filename": path})
            whole = url + "&" + urlencode({"value": text})
            paste = len(whole) > MAX_URL
            url = url if paste else whole
        if paste:
            write = getattr(ctx.host, "clipboard_write", None)
            if not (write and write(text)):
                ctx.session.raw(osc52(text))
            ctx.out(ctx.t("propose.paste") + "\n")
    ctx.out(ctx.t("propose.then") + "\n")
    if len(every) > 1:
        ctx.out(ctx.t("propose.next") + "\n")
    return _open(ctx, url)
