"""Edits to installed packages, kept in a layer of their own (terminal#2).

When a file inside an installed package is written from the terminal, the
first time:
  - the original is copied to  <store>/originals/<package>/<file>
  - the new content is kept in <store>/files/<package>/<file>
  - index.json notes the package, its version and the file.

<store> is ~/.local/share/emkay-terminal, which in Emkay lives in the
browser's IndexedDB like the rest of ~/.local, so it survives a reload.

Where a package can't be written – in Emkay, the skills that come with the
site are read from a read-only bundle (web/bundle-fs.js) – the whole package
folder is copied to <store>/site/<folder> the first time one of its files is
edited, the edit goes into the copy, and <store>/site is put first on
sys.path, so Python imports the copy. Elsewhere the file is edited in place.

At start, `apply()` lays every kept edit back (Emkay calls it before the
skills load): in place, or by putting <store>/site first on sys.path. An edit
whose package has a new version since is not applied – a copy of the old
version is removed, so the new one is used – and is reported as stale and
still shown by `diff()`, so nothing is lost and nothing breaks.

`diff()` shows the edits, `reset()` takes them away.
"""
import difflib
import importlib
import json
import os
import shutil
import sys
from importlib import metadata

STORE = os.path.expanduser("~/.local/share/emkay-terminal")


def _installed() -> dict:
    """{package name (lower case): version} – the first found wins, as for import."""
    out = {}
    for dist in metadata.distributions():
        out.setdefault(dist.metadata["Name"].lower(), dist.version)
    return out


def _writable(path: str) -> bool:
    """Can this file really be written? os.access only reads the mode, and in
    Emkay's browser the bundle's folders can look writable and still refuse a new
    file (EPERM) – so a new file is tried for real, with a file of our own."""
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.access(folder, os.W_OK):
        return False
    if os.path.exists(path) and not os.path.isdir(path):
        # opening is not enough: Emkay's bundle opens a file for writing, and says
        # no (EIO) to the first byte – so the folder is tried below as well
        try:
            with open(path, "ab"):
                pass
        except OSError:
            return False
    try_file = os.path.join(folder, f".emkay-terminal-{os.getpid()}.try")
    try:
        with open(try_file, "wb"):
            pass
        os.remove(try_file)
        return True
    except OSError:
        return False


class Overlay:
    def __init__(self, store: str = STORE):
        self.store = store
        self.index_file = os.path.join(store, "index.json")
        self.site = os.path.join(store, "site")
        self._tops = None      # {(site root, top-level name): (dist name, version)} – every package
        self._found = {}       # the same, for the folders looked up so far
        self.stale = []        # entries not applied: their package has a new version
        self._moved = ((), {})  # (the index as it was, {folder of a copied package: its copy})

    # -- where a file is now ---------------------------------------------------------

    def current(self, real: str) -> str:
        """The file that is used: in the package's copy, when the package has one.

        /lib/emkay/ovos_padatious/x.py is still there after an edit, as it came. What
        Python imports, and what the next edit must build on, is the copy.
        """
        if not real:
            return real
        try:
            st = os.stat(self.index_file)
        except OSError:
            return real
        seen = (st.st_mtime_ns, st.st_size)
        if self._moved[0] != seen:
            self._moved = (seen, {os.path.join(e["root"], e["top"]): os.path.join(self.site, e["top"])
                                  for e in self.entries() if e.get("copied")})
        for folder, copy in self._moved[1].items():
            if (real == folder or real.startswith(folder + os.sep)) and os.path.exists(copy):
                return copy + real[len(folder):]
        return real

    # -- which package a file belongs to ------------------------------------------

    def _packages(self) -> dict:
        if self._tops is None:
            self._tops = {}
            site = os.path.realpath(self.site)
            for dist in metadata.distributions():
                try:
                    root = os.path.realpath(str(dist.locate_file("")))
                    files = dist.files or []
                except Exception:
                    continue
                if root == site:
                    continue
                name = dist.metadata["Name"]
                for f in files:
                    parts = f.parts
                    if not parts or parts[0].endswith((".dist-info", ".egg-info")) or parts[0] in ("..", "__pycache__"):
                        continue
                    self._tops.setdefault((root, parts[0]), (name, dist.version))
        return self._tops

    def owner(self, real: str):
        """(package, version, root, path in the package) for a file inside an installed package."""
        if not real:
            return None
        real = os.path.realpath(real)
        site = os.path.realpath(self.site)
        if real.startswith(site + os.sep):
            rel = os.path.relpath(real, site)
            top = rel.split(os.sep)[0]
            for e in self.entries():
                if e.get("top") == top and e.get("copied"):
                    return e["package"], e["version"], site, rel
            return None
        for root in self._roots():
            if real.startswith(root + os.sep):
                top = os.path.relpath(real, root).split(os.sep)[0]
                if (root, top) not in self._found:
                    self._found[(root, top)] = self._package_of(root, top)
                hit = self._found[(root, top)]
                if hit:
                    return hit[0], hit[1], root, os.path.relpath(real, root)
        return None

    def _roots(self) -> list:
        """The folders on sys.path, the deepest first."""
        site = os.path.realpath(self.site)
        roots = {os.path.realpath(p) for p in sys.path if p and os.path.isdir(p)} - {site}
        return sorted(roots, key=len, reverse=True)

    def _package_of(self, root: str, top: str):
        """(dist name, version) of the package with `top` in `root`.

        The package named like the folder is tried first: reading every package's
        file list takes minutes in a browser (Emkay), one takes a moment.
        """
        name = top[:-3] if top.endswith(".py") else top
        for guess in dict.fromkeys((name, name.replace("_", "-"))):
            try:
                dist = metadata.distribution(guess)
                if os.path.realpath(str(dist.locate_file(""))) != root:
                    continue
                if any(f.parts and f.parts[0] == top for f in dist.files or []):
                    return dist.metadata["Name"], dist.version
            except Exception:
                continue
        return self._packages().get((root, top))

    def forget(self):
        self._tops = None
        self._found = {}

    # -- the index ------------------------------------------------------------------

    def entries(self) -> list:
        try:
            with open(self.index_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _save(self, entries: list):
        os.makedirs(self.store, exist_ok=True)
        with open(self.index_file, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=1)

    def _find(self, entries, package, path):
        for e in entries:
            if e["package"] == package and e["path"] == path:
                return e
        return None

    def _original(self, e) -> str:
        return os.path.join(self.store, "originals", e["package"], e["path"])

    def _kept(self, e) -> str:
        return os.path.join(self.store, "files", e["package"], e["path"])

    def _target(self, e) -> str:
        return os.path.join(self.site if e.get("copied") else e["root"], e["path"])

    # -- writing ----------------------------------------------------------------------

    def before_write(self, real: str) -> str:
        """Remember the original of a package file the first time it is written.

        Returns the path to write to: the file itself, or – for a package that
        can't be written – the file in the package's copy under site/.
        """
        own = self.owner(real)
        if not own:
            return real
        package, version, root, path = own
        top = path.split(os.sep)[0]
        copied = os.path.realpath(root) == os.path.realpath(self.site)
        if not copied and not _writable(real):
            self._copy(root, top)
            copied = True
        entries = self.entries()
        if not self._find(entries, package, path):
            source = os.path.join(root, path)
            e = {"package": package, "version": version, "path": path, "top": top,
                 "root": root if not copied else self._first_root(entries, package, root),
                 "copied": copied, "new": not os.path.exists(source)}
            if not e["new"]:
                os.makedirs(os.path.dirname(self._original(e)), exist_ok=True)
                shutil.copyfile(source, self._original(e))
            entries.append(e)
            self._save(entries)
        return os.path.join(self.site, path) if copied else real

    def _first_root(self, entries, package, root):
        """Where a copied package came from (kept for its first file; the copy is in site/)."""
        for e in entries:
            if e["package"] == package and e.get("copied"):
                return e["root"]
        return root

    def _copy(self, root: str, top: str):
        """The package's folder copied to site/, put first on sys.path."""
        dest = os.path.join(self.site, top)
        if not os.path.exists(dest):
            os.makedirs(self.site, exist_ok=True)
            shutil.copytree(os.path.join(root, top), dest, copy_function=shutil.copyfile,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            # the folders come with the bundle's read-only mode: the copy is ours to write
            for folder, _, _ in os.walk(dest):
                os.chmod(folder, 0o755)
        self._use_site()

    def _use_site(self):
        if self.site in sys.path:
            sys.path.remove(self.site)
        sys.path.insert(0, self.site)
        importlib.invalidate_caches()

    def after_write(self, real: str):
        """Keep the new content, so it can be laid back after a reload."""
        own = self.owner(real)
        if not own:
            return
        package, _, _, path = own
        e = self._find(self.entries(), package, path)
        if e:
            os.makedirs(os.path.dirname(self._kept(e)), exist_ok=True)
            shutil.copyfile(real, self._kept(e))

    # -- start ------------------------------------------------------------------------

    def apply(self) -> dict:
        """Lay the kept edits back. {"applied": n, "stale": [entries]}"""
        installed = _installed()
        applied, self.stale = 0, []
        copies = False
        for e in self.entries():
            now = installed.get(e["package"].lower())
            if now != e["version"]:
                self.stale.append(dict(e, now=now))
                if e.get("copied"):   # the copy is of the old version: the new one is used
                    shutil.rmtree(os.path.join(self.site, e["top"]), ignore_errors=True)
                continue
            if e.get("copied"):
                copies = copies or os.path.isdir(os.path.join(self.site, e["top"]))
                applied += 1
                continue
            kept = self._kept(e)
            if not os.path.exists(kept):
                continue
            target = self._target(e)
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(kept, target)
                applied += 1
            except OSError:
                self.stale.append(dict(e, now=now))
        if copies:
            self._use_site()
        return {"applied": applied, "stale": self.stale}

    # -- looking and undoing ------------------------------------------------------------

    def _matches(self, e, what) -> bool:
        if not what:
            return True
        return what in (e["package"], e["path"]) or self._target(e) == what \
            or e["path"].startswith(what.rstrip("/") + "/") or e["package"].replace("-", "_") == what.replace("-", "_")

    def select(self, what=None) -> list:
        return [e for e in self.entries() if self._matches(e, what)]

    def diff(self, what=None) -> str:
        out = []
        for e in self.select(what):
            try:
                before = [] if e["new"] else open(self._original(e), encoding="utf-8", errors="replace").read().splitlines(True)
                after = open(self._kept(e), encoding="utf-8", errors="replace").read().splitlines(True)
            except OSError:
                continue
            label = f"{e['package']} {e['version']}/{e['path']}"
            # a file's last line may have no line break: every line of the diff gets its own
            out.extend(line if line.endswith("\n") else line + "\n"
                       for line in difflib.unified_diff(before, after, f"a/{label}", f"b/{label}"))
        return "".join(out)

    def reset(self, what=None) -> int:
        """Put the originals back and forget the edits. Returns how many."""
        entries = self.entries()
        gone = [e for e in entries if self._matches(e, what)]
        left = [e for e in entries if e not in gone]
        installed = _installed()
        for e in gone:
            target = self._target(e)
            try:
                if installed.get(e["package"].lower()) != e["version"]:
                    pass   # a new version is installed: it is already as it came, leave it
                elif e["new"]:
                    if os.path.exists(target):
                        os.remove(target)
                elif os.path.exists(self._original(e)):
                    shutil.copyfile(self._original(e), target)
            except OSError:
                pass
            for f in (self._original(e), self._kept(e)):
                if os.path.exists(f):
                    os.remove(f)
        # a copy nothing is edited in any more goes: the installed package is used again
        for top in {e["top"] for e in gone if e.get("copied")} - {e["top"] for e in left if e.get("copied")}:
            shutil.rmtree(os.path.join(self.site, top), ignore_errors=True)
        importlib.invalidate_caches()
        self._save(left)
        return len(gone)
