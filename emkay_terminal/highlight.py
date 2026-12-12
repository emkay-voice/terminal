"""Colours for nano: a small highlighter for the files a skill is made of.

Python, JSON, YAML, Markdown, shell, and OVOS' own .dialog/.intent/.voc/.entity
(slots, alternatives, optional words) – which a general highlighter doesn't
know. Lines are coloured one at a time; Python carries a state between lines
(inside a triple-quoted string). Kept small on purpose: it runs in the browser.
"""
import keyword
import re

KEYWORD = "\x1b[38;5;170m"
STRING = "\x1b[38;5;114m"
COMMENT = "\x1b[38;5;245m"
NUMBER = "\x1b[38;5;209m"
NAME = "\x1b[38;5;39m"
SPECIAL = "\x1b[38;5;221m"
OFF = "\x1b[0m"

BUILTINS = {"print", "len", "range", "dict", "list", "set", "tuple", "str", "int", "float", "bool", "open",
            "isinstance", "super", "self", "cls", "enumerate", "zip", "sorted", "min", "max", "any", "all",
            "getattr", "setattr", "hasattr", "type", "Exception", "None", "True", "False"}

#: file ending → syntax
BY_ENDING = {".py": "python", ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".md": "markdown",
             ".sh": "shell", ".emkayrc": "shell", ".dialog": "ovos", ".intent": "ovos", ".voc": "ovos",
             ".entity": "ovos", ".rx": "ovos", ".toml": "yaml", ".cfg": "yaml", ".conf": "shell"}

SYNTAXES = ("python", "json", "yaml", "markdown", "shell", "ovos")


def syntax_for(path: str):
    name = path.rsplit("/", 1)[-1].lower()
    if name in ("dockerfile", "makefile"):
        return "shell"
    for ending, syntax in BY_ENDING.items():
        if name.endswith(ending):
            return syntax
    return None


_PY = re.compile(r"""
    (?P<comment>\#.*)
  | (?P<tstring>[rbfuRBFU]{0,2}(?:'''|\"\"\"))
  | (?P<string>[rbfuRBFU]{0,2}(?:'(?:[^'\\]|\\.)*'?|"(?:[^"\\]|\\.)*"?))
  | (?P<deco>^\s*@[\w.]+)
  | (?P<defname>(?<=\bdef\s)\w+|(?<=\bclass\s)\w+)
  | (?P<number>\b(?:0[xob][\da-fA-F_]+|\d[\d_]*(?:\.\d*)?(?:e[+-]?\d+)?j?)\b)
  | (?P<word>\b[A-Za-z_]\w*\b)
""", re.X)


def _python(line, state):
    spans, pos = [], 0
    if state:                                   # inside a triple-quoted string
        end = line.find(state)
        if end < 0:
            return [(0, len(line), STRING)], state
        spans.append((0, end + 3, STRING))
        pos, state = end + 3, None
    while pos < len(line):
        m = _PY.search(line, pos)
        if not m:
            break
        kind, a, b = m.lastgroup, m.start(), m.end()
        if kind == "tstring":
            quote = m.group()[-3:]
            end = line.find(quote, b)
            if end < 0:
                spans.append((a, len(line), STRING))
                return spans, quote
            b = end + 3
            spans.append((a, b, STRING))
        elif kind == "word":
            w = m.group()
            if keyword.iskeyword(w) or w in ("match", "case"):
                spans.append((a, b, KEYWORD))
            elif w in BUILTINS:
                spans.append((a, b, NAME))
        else:
            spans.append((a, b, {"comment": COMMENT, "string": STRING, "deco": SPECIAL,
                                 "defname": NAME, "number": NUMBER}[kind]))
        pos = max(b, pos + 1)
    return spans, state


def _rules(line, rules):
    spans, pos = [], 0
    while pos < len(line):
        best = None
        for rx, colour in rules:
            m = rx.search(line, pos)
            if m and (best is None or m.start() < best[0].start()):
                best = (m, colour)
        if not best:
            break
        m, colour = best
        if m.end() > m.start():
            g = m.lastindex or 0
            spans.append((m.start(g), m.end(g), colour))
        pos = max(m.end(), pos + 1)
    return spans


_JSON = [(re.compile(r'("(?:[^"\\]|\\.)*")\s*:'), NAME), (re.compile(r'"(?:[^"\\]|\\.)*"'), STRING),
         (re.compile(r"\b(?:true|false|null)\b"), KEYWORD), (re.compile(r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), NUMBER)]
_YAML = [(re.compile(r"(?:^|\s)(#.*)"), COMMENT), (re.compile(r"^(\s*-?\s*[\w.\-\"']+)\s*[:=]"), NAME),
         (re.compile(r"^\s*(\[[^\]]+\])"), SPECIAL),
         (re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'"), STRING),
         (re.compile(r"\b(?:true|false|yes|no|null|True|False|None)\b"), KEYWORD),
         (re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?\b"), NUMBER)]
_MD = [(re.compile(r"^#{1,6}\s.*"), NAME), (re.compile(r"`[^`]*`"), STRING),
       (re.compile(r"\*\*[^*]+\*\*|__[^_]+__"), SPECIAL), (re.compile(r"\[[^\]]*\]\([^)]*\)"), KEYWORD),
       (re.compile(r"^\s*(?:[-*+]|\d+\.)\s"), NUMBER), (re.compile(r"^```.*"), COMMENT)]
_SH = [(re.compile(r"(?:^|\s)(#.*)"), COMMENT), (re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'"), STRING),
       (re.compile(r"\$\{?\w+\}?|\$[@?#0-9]"), NAME),
       (re.compile(r"\b(?:if|then|else|elif|fi|for|while|do|done|case|esac|in|function|return|export|alias|source)\b"), KEYWORD),
       (re.compile(r"&&|\|\||[|;>]"), SPECIAL)]
_OVOS = [(re.compile(r"^\s*#.*"), COMMENT), (re.compile(r"\{[^}]*\}"), NAME), (re.compile(r"[()|]"), KEYWORD),
         (re.compile(r"[\[\]]"), SPECIAL), (re.compile(r"\(\?P<\w+>"), NAME)]

_BY_SYNTAX = {"json": _JSON, "yaml": _YAML, "markdown": _MD, "shell": _SH, "ovos": _OVOS}


def spans(syntax, line, state=None):
    """([(start, end, colour)], state for the next line)."""
    if syntax == "python":
        return _python(line, state)
    rules = _BY_SYNTAX.get(syntax)
    return (_rules(line, rules) if rules else []), None


def paint(line, line_spans, left, width):
    """The visible part line[left:left+width], with colours; spans are in line's columns."""
    end = left + width
    out, pos = [], left
    for a, b, colour in sorted(line_spans):
        a, b = max(a, pos), min(b, end)
        if a >= b:
            continue
        out.append(line[pos:a])
        out.append(colour + line[a:b] + OFF)
        pos = b
    out.append(line[pos:end])
    return "".join(out)
