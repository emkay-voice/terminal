"""The Emkay family in one file – every bus message, component and setting, in short.

A copy of the technical manual's family.json (emkay.ai/technical-manual), brought
along in the package so `explain` and `bus listen -e` work without a network. A
workflow keeps the copy up to date (.github/workflows/family.yml).
"""
import fnmatch
import json
import os

_PATH = os.path.join(os.path.dirname(__file__), "data", "family.json")
_DATA = None


def data():
    global _DATA
    if _DATA is None:
        try:
            with open(_PATH, encoding="utf-8") as f:
                _DATA = json.load(f)
        except (OSError, ValueError):
            _DATA = {"m": {}, "c": {}, "s": {}}
    return _DATA


def message(name):
    """A message's entry – also when its name is one of a pattern's (ovos.teacher.math.calm → ovos.teacher.{id}.calm)."""
    m = data()["m"]
    if name in m:
        return name, m[name]
    for pat, x in m.items():
        if "{" in pat and _pattern(pat).match(name):
            return pat, x
    return None, None


def describe(name):
    """What a message does in one line, or "" – for bus listen -e."""
    return (message(name)[1] or {}).get("d", "")


def component(name):
    """A component by its repo name, or by a part of it when only one has that part (intercom → ovos-skill-intercom)."""
    c = data()["c"]
    if name in c:
        return name
    hits = [n for n in c if name.lower() in n.lower()]
    return hits[0] if len(hits) == 1 else None


def settings(name=None):
    """component/setting -> entry, for one component or all."""
    s = data()["s"]
    return {k: v for k, v in s.items() if name is None or k.split("/", 1)[0] == name}


def find(word, limit=15):
    """Messages, components and settings whose name or text has the word: [(kind, name, text)]."""
    w = word.lower()
    if any(ch in word for ch in "*?["):
        return [("message", n, x.get("d", "")) for n, x in sorted(data()["m"].items())
                if fnmatch.fnmatch(n, word)][:limit]
    out = []
    for n, x in sorted(data()["m"].items()):
        if w in n.lower() or w in x.get("d", "").lower():
            out.append(("message", n, x.get("d", "")))
    for n, x in sorted(data()["c"].items()):
        if w in n.lower() or w in x.get("d", "").lower():
            out.append(("component", n, x.get("d", "")))
    for n, x in sorted(data()["s"].items()):
        if w in n.lower() or w in (x.get("l") or "").lower():
            out.append(("setting", n, x.get("l") or ""))
    # names first, then the ones only their text has the word in
    out.sort(key=lambda h: (w not in h[1].lower(), h[0] != "message"))
    return out[:limit]


def made():
    return data().get("made", "")


def _pattern(name):
    import re
    return re.compile("^" + re.sub(r"\\\{[^}]*\\\}", r"[^.:]+", re.escape(name)) + "$")
