"""Checking JSON and YAML, and turning one into the other (terminal#38, #39).

nano checks a file before it saves it, `ovos-config check` checks the layers of
mycroft.conf, and nano's YAML view (Alt+Y) goes through `load`/`dump`.

mycroft.conf may have whole-line `//` comments – OpenVoiceOS reads it with
load_commented_json – so a .conf file is checked with those lines blanked out
(the line numbers stay right).

YAML needs PyYAML (it is in Pyodide); without it a YAML file isn't checked and
the YAML view isn't offered. The loader keeps on/off/yes/no as text, as JSON
would: only true and false are true and false.
"""
import json
import re

try:
    import yaml
except ImportError:     # pragma: no cover – the YAML parts are simply not there
    yaml = None

JSON, YAML = "json", "yaml"


class Problem:
    """What is wrong, where: line and column count from 1."""

    def __init__(self, line, col, what, detail=""):
        self.line, self.col, self.what, self.detail = line, col, what, detail

    def say(self, t):
        return t("check.at", line=self.line, col=self.col, what=t("check." + self.what, detail=self.detail))


def kind_of(path, text=""):
    """The format a file is in: json, yaml or None."""
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith(".json"):
        return JSON
    if name.endswith((".yaml", ".yml")):
        return YAML
    if name.endswith(".conf") and text.lstrip().startswith(("{", "//")) and _comments_off(text).lstrip().startswith("{"):
        return JSON
    return None


def _comments_off(text):
    """Whole-line // comments blanked out, as OpenVoiceOS reads mycroft.conf."""
    return "\n".join("" if line.lstrip().startswith("//") else line for line in text.split("\n"))


#: json's messages -> plain words (check.<key> in the locale files)
_JSON_WORDS = [
    ("Expecting ',' delimiter", "comma"),
    ("Expecting ':' delimiter", "colon"),
    ("Expecting property name enclosed in double quotes", "name"),
    ("Illegal trailing comma", "trailing_comma"),
    ("Expecting value", "value"),
    ("Unterminated string", "quote"),
    ("Invalid control character", "control"),
    ("Extra data", "extra"),
    ("Invalid \\escape", "escape"),
]


def _json_problem(text):
    try:
        json.loads(_comments_off(text))
        return None
    except json.JSONDecodeError as e:
        what = next((key for start, key in _JSON_WORDS if e.msg.startswith(start)), "other")
        line, col = e.lineno, e.colno
        if what == "name":
            # {"a": 1,} – Python says a name is missing after the comma; say what it is
            before = _comments_off(text)[:e.pos].rstrip()
            if before.endswith(","):
                what = "trailing_comma"
                line = before.count("\n") + 1
                col = len(before) - before.rfind("\n")
        return Problem(line, col, what, e.msg)


class _Loader(yaml.SafeLoader if yaml else object):
    """Safe, and only true/false are booleans (not on, off, yes, no)."""


if yaml:
    _Loader.yaml_implicit_resolvers = {
        k: [r for r in v if r[0] != "tag:yaml.org,2002:bool"]
        for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}
    _Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
                                  list("tTfF"))


def _yaml_problem(text):
    if yaml is None:
        return None
    try:
        yaml.load(text, Loader=_Loader)
        return None
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        what = getattr(e, "problem", None) or str(e)
        if mark is None:
            return Problem(1, 1, "other", what)
        return Problem(mark.line + 1, mark.column + 1, "yaml", what)


def problem(kind, text):
    """None when the text is fine, otherwise a Problem."""
    if kind == JSON:
        return _json_problem(text)
    if kind == YAML:
        return _yaml_problem(text)
    return None


def can_switch():
    return yaml is not None


def load(kind, text):
    if kind == JSON:
        return json.loads(_comments_off(text))
    return yaml.load(text, Loader=_Loader)


def _indent(text):
    """How deep the file indents (JSON), so writing it back keeps its look."""
    for line in text.split("\n"):
        stripped = line.lstrip(" ")
        if stripped and stripped != line and not line.startswith("\t"):
            return len(line) - len(stripped)
    return 2


def dump(kind, data, like=""):
    """`data` in `kind`, ending with a newline; `like` is the old text, for JSON's indent."""
    if kind == JSON:
        return json.dumps(data, indent=_indent(like), ensure_ascii=False) + "\n"
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000)
