"""Paths as the user sees them, and the real files behind them.

The terminal shows the machine's own file system – in Emkay that is
Pyodide's, with the same paths as a real OVOS – plus one made-up folder:

    /opt/emkay/skills/<skill id>   the folder each installed skill lives in

so nobody needs to know where site-packages is. Paths the user types and
sees are "virtual"; `real()` turns one into the file behind it.

Writes go through `write_bytes()`, which tells the overlay first (overlay.py),
so an edit inside an installed package is kept and survives an update.
"""
import os
import posixpath
import shutil

def _virtual_dirs(skills: str) -> dict:
    """The folders above the skills folder: /opt/emkay/skills -> {"/opt": ["emkay"], "/opt/emkay": ["skills"]}."""
    out, parts = {}, skills.strip("/").split("/")
    for i in range(1, len(parts)):
        out["/" + "/".join(parts[:i])] = [parts[i]]
    return out


class FS:
    #: Session.tick: busy, show it, let Ctrl+C in
    tick = staticmethod(lambda: None)

    def __init__(self, host, overlay=None):
        self.host = host
        self.overlay = overlay
        self.home = os.path.expanduser("~")
        self.cwd = self.home
        self._skills = None
        #: the made-up folder with every skill's folder (the Host names it, terminal#12)
        self.SKILLS = getattr(host, "skills_folder", "/opt/emkay/skills").rstrip("/")
        self._VIRTUAL_DIRS = _virtual_dirs(self.SKILLS)

    # -- names --------------------------------------------------------------------

    def skills(self) -> dict:
        if self._skills is None:
            self._skills = self.host.skill_dirs()
        return self._skills

    def forget(self):
        """Skills were installed or removed: look again next time."""
        self._skills = None

    def abs(self, path: str) -> str:
        """A typed path made absolute and tidy (virtual)."""
        if not path:
            return self.cwd
        if path == "~" or path.startswith("~/"):
            path = self.home + path[1:]
        if not path.startswith("/"):
            path = posixpath.join(self.cwd, path)
        out = posixpath.normpath(path)
        return "/" if out.startswith("//") and out.strip("/") == "" else out

    def show(self, vpath: str) -> str:
        """A virtual path as the prompt shows it (~ for home)."""
        if vpath == self.home:
            return "~"
        if vpath.startswith(self.home + "/"):
            return "~" + vpath[len(self.home):]
        return vpath

    def real(self, vpath: str) -> str:
        """The file behind a virtual path (None for the made-up folders themselves)."""
        vpath = self.abs(vpath)
        if vpath in self._VIRTUAL_DIRS or vpath == self.SKILLS:
            return None
        if vpath.startswith(self.SKILLS + "/"):
            rest = vpath[len(self.SKILLS) + 1:].split("/", 1)
            folder = self.skills().get(rest[0])
            if not folder:
                return os.path.join("/nonexistent-skill", rest[0])
            return os.path.join(folder, rest[1]) if len(rest) > 1 else folder
        return self.overlay.current(vpath) if self.overlay else vpath

    # -- questions ----------------------------------------------------------------

    def exists(self, vpath: str) -> bool:
        vpath = self.abs(vpath)
        if vpath in self._VIRTUAL_DIRS or vpath == self.SKILLS:
            return True
        return os.path.lexists(self.real(vpath))

    def isdir(self, vpath: str) -> bool:
        vpath = self.abs(vpath)
        if vpath in self._VIRTUAL_DIRS or vpath == self.SKILLS:
            return True
        return os.path.isdir(self.real(vpath))

    def listdir(self, vpath: str) -> list:
        vpath = self.abs(vpath)
        if vpath == self.SKILLS:
            return sorted(self.skills())
        names = []
        self.tick()
        if vpath in self._VIRTUAL_DIRS:
            if os.path.isdir(vpath):     # a real /opt: what is in it, and the made-up folder
                names = os.listdir(vpath)
        else:
            names = os.listdir(self.real(vpath))
        top = self.SKILLS.strip("/").split("/")[0]
        extra = self._VIRTUAL_DIRS.get(vpath, []) + ([top] if vpath == "/" else [])
        return sorted(set(names) | set(extra))

    def stat(self, vpath: str):
        real = self.real(vpath)
        return os.stat(real) if real else None

    def is_virtual(self, vpath: str) -> bool:
        vpath = self.abs(vpath)
        return vpath in self._VIRTUAL_DIRS or vpath == self.SKILLS

    # -- reading and writing --------------------------------------------------------

    def read_bytes(self, vpath: str) -> bytes:
        self.tick()
        with open(self.real(vpath), "rb") as f:
            return f.read()

    def read_text(self, vpath: str) -> str:
        return self.read_bytes(vpath).decode("utf-8", errors="replace")

    def write_bytes(self, vpath: str, data: bytes, append: bool = False):
        real = self.real(vpath)
        if self.overlay:
            moved = self.overlay.before_write(real) or real
            if moved != real:          # the package was copied to the overlay: write there
                self.forget()          # and its skill folder is the copy from now on
                if append and not os.path.exists(moved) and os.path.exists(real):
                    shutil.copyfile(real, moved)
                os.makedirs(os.path.dirname(moved), exist_ok=True)
                real = moved
        with open(real, "ab" if append else "wb") as f:
            f.write(data)
        if self.overlay:
            self.overlay.after_write(real)

    def write_text(self, vpath: str, text: str, append: bool = False):
        self.write_bytes(vpath, text.encode("utf-8"), append)

    def owner(self, vpath: str):
        """The installed package a file belongs to, or None."""
        real = self.real(vpath)
        return self.overlay.owner(real) if (self.overlay and real) else None

    def mkdir(self, vpath: str, parents: bool = False):
        real = self.real(vpath)
        if parents:
            os.makedirs(real, exist_ok=True)
        else:
            os.mkdir(real)

    def remove(self, vpath: str, recursive: bool = False):
        real = self.real(vpath)
        if os.path.isdir(real) and not os.path.islink(real):
            if recursive:
                shutil.rmtree(real)
            else:
                os.rmdir(real)
        else:
            os.remove(real)

    def rename(self, src: str, dst: str):
        os.replace(self.real(src), self.real(dst))
