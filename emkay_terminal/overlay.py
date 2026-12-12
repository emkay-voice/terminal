"""Edits to installed packages, kept in a layer of their own (terminal#2).

When a file inside an installed package is written from the terminal, the
first time:
  - the original is copied to  <store>/originals/<package>/<file>
  - the new content is kept in <store>/files/<package>/<file>
  - index.json notes the package, its version and the file.

<store> is ~/.local/share/emkay-terminal, which in Emkay lives in the
browser's IndexedDB like the rest of ~/.local, so it survives a reload –
while the package itself, when it shipped with the site, does not.

At start, `apply()` lays every kept edit back over its package (Emkay calls
it before the skills load). An edit whose package has a new version since is
not applied; it is reported as stale and still shown by `diff()`, so nothing
is lost and nothing breaks.

`diff()` shows the edits, `reset()` takes them away.
"""
import difflib
import json
import os
import shutil
from importlib import metadata

STORE = os.path.expanduser("~/.local/share/emkay-terminal")


def _installed() -> dict:
    """{package name (lower case): version} – the first found wins, as for import."""
    out = {}
    for dist in metadata.distributions():
        out.setdefault(dist.metadata["Name"].lower(), dist.version)
    return out


class Overlay:
    def __init__(self, store: str = STORE):
        self.store = store
        self.index_file = os.path.join(store, "index.json")
        self._tops = None      # {(site root, top-level name): (dist name, version)}
        self.stale = []        # entries not applied: their package has a new version

    # -- which package a file belongs to ------------------------------------------

    def _packages(self) -> dict:
        if self._tops is None:
            self._tops = {}
            for dist in metadata.distributions():
                try:
                    root = os.path.realpath(str(dist.locate_file("")))
                    files = dist.files or []
                except Exception:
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
        for (root, top), (name, version) in self._packages().items():
            if real == os.path.join(root, top) or real.startswith(os.path.join(root, top) + os.sep):
                return name, version, root, os.path.relpath(real, root)
        return None

    def forget(self):
        self._tops = None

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

    # -- writing ----------------------------------------------------------------------

    def before_write(self, real: str):
        """Remember the original of a package file the first time it is written."""
        own = self.owner(real)
        if not own:
            return
        package, version, root, path = own
        entries = self.entries()
        if self._find(entries, package, path):
            return
        e = {"package": package, "version": version, "path": path, "root": root,
             "new": not os.path.exists(real)}
        if not e["new"]:
            os.makedirs(os.path.dirname(self._original(e)), exist_ok=True)
            shutil.copyfile(real, self._original(e))
        entries.append(e)
        self._save(entries)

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
        """Lay the kept edits back over their packages. {"applied": n, "stale": [entries]}"""
        installed = _installed()
        applied, self.stale = 0, []
        for e in self.entries():
            now = installed.get(e["package"].lower())
            if now != e["version"]:
                self.stale.append(dict(e, now=now))
                continue
            kept = self._kept(e)
            if not os.path.exists(kept):
                continue
            target = os.path.join(e["root"], e["path"])
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(kept, target)
                applied += 1
            except OSError:
                self.stale.append(dict(e, now=now))
        return {"applied": applied, "stale": self.stale}

    # -- looking and undoing ------------------------------------------------------------

    def _matches(self, e, what) -> bool:
        if not what:
            return True
        return what in (e["package"], e["path"]) or os.path.join(e["root"], e["path"]) == what \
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
            out.extend(difflib.unified_diff(before, after, f"a/{label}", f"b/{label}"))
            if out and not out[-1].endswith("\n"):
                out[-1] += "\n"
        return "".join(out)

    def reset(self, what=None) -> int:
        """Put the originals back and forget the edits. Returns how many."""
        entries = self.entries()
        gone = [e for e in entries if self._matches(e, what)]
        installed = _installed()
        for e in gone:
            target = os.path.join(e["root"], e["path"])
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
        self._save([e for e in entries if e not in gone])
        return len(gone)
