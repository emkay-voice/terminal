"""What the terminal runs on: the OVOS around it.

The terminal never knows whether it is in Emkay's worker in a browser, on
Emkay Home or on a raspOVOS. Whoever opens it gives it a Host that answers
the few questions it has; this base class answers them for any OVOS on the
machine it runs on, so `emkay-terminal` works on a real OVOS as it is.
Emkay's worker gives it a subclass (py/emkay_mobile/terminal.py in emkay).
"""
import os
import sys
import threading
from importlib import metadata, util

#: Entry point groups OVOS skills are found under (new and old name).
SKILL_GROUPS = ("opm.skill", "ovos.plugin.skill")


class Host:
    #: The name in the prompt (emkay@<name>).
    name = "ovos"
    #: Emkay's profile (full/light), or None when it isn't an Emkay.
    profile = None

    def __init__(self, lang: str = None):
        self.lang = lang or _config_lang() or "en"

    # -- what is running --------------------------------------------------------

    def version(self) -> str:
        """The assistant's version, for the welcome and `emkay status`."""
        for name in ("ovos-core", "ovos_core"):
            try:
                return f"ovos-core {metadata.version(name)}"
            except metadata.PackageNotFoundError:
                pass
        return "OpenVoiceOS"

    def status(self) -> list:
        """[(text key, value)] for `emkay status`, in order."""
        rows = [("st.version", self.version())]
        if self.profile:
            rows.append(("st.profile", self.profile))
        rows += [
            ("st.language", self.lang),
            ("st.python", sys.version.split()[0]),
            ("st.skills", str(len(self.skill_dirs()))),
        ]
        return rows

    def skill_dirs(self) -> dict:
        """{skill id: the folder its code is in}, for /opt/emkay/skills."""
        out = {}
        for group in SKILL_GROUPS:
            try:
                eps = metadata.entry_points(group=group)
            except TypeError:   # Python < 3.10
                eps = metadata.entry_points().get(group, [])
            for ep in eps:
                if ep.name in out:
                    continue
                folder = _module_dir(ep.value.split(":")[0])
                if folder:
                    out[ep.name] = folder
        return dict(sorted(out.items()))

    # -- time -------------------------------------------------------------------

    def every(self, seconds: float, fn):
        """Call fn every `seconds` until the returned stop() is called (for tail -f).

        A thread here; Emkay's worker has none, so its Host uses the page's timers.
        """
        stopped = threading.Event()

        def loop():
            while not stopped.wait(seconds):
                fn()
        threading.Thread(target=loop, daemon=True).start()
        return stopped.set


def _module_dir(module: str):
    """The folder a module lives in, without importing it (a skill isn't loaded twice)."""
    top = module.split(".")[0]
    try:
        spec = util.find_spec(top)
    except (ImportError, ValueError):
        return None
    if not spec:
        return None
    if spec.submodule_search_locations:
        base = list(spec.submodule_search_locations)[0]
    elif spec.origin:
        base = os.path.dirname(spec.origin)
    else:
        return None
    rest = module.split(".")[1:]
    path = os.path.join(base, *rest)
    return path if os.path.isdir(path) else base


def _config_lang():
    try:
        from ovos_config import Configuration
        return Configuration().get("lang")
    except Exception:
        return None
