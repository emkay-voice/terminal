"""Shell scripts (terminal#52): if, for, while/until, case and functions, as sh has them.

The terminal runs a line or a script as a queue (Session._queue) of simple
command lines, each read by parse() when its turn comes – so a variable set on
one is seen on the next, and a command may take its time (an install, tail -f)
without holding the browser. The structures here are compiled into that queue:
a condition runs, and a step looks at $? when its turn comes and puts the right
body in front of the rest. A loop puts itself back after its body. break,
continue, return and exit take the queue away up to the marker they belong to.

    split()    the raw text into commands, at newlines and ; (not inside quotes,
               $(…) or `…`), with ;; on its own for case
    read()     those into a tree: Cmd, If, Loop, For, Case, Func
    compile()  the tree into queue items (Session runs them)
"""
import fnmatch
import re
from dataclasses import dataclass, field

KEYWORDS = {"if", "then", "elif", "else", "fi", "for", "while", "until", "do", "done",
            "case", "esac", "{", "}", "function"}
#: a loop that runs this many times is stopped – a browser can't take an endless one
MAX_TURNS = 100000


class ShellError(ValueError):
    pass


class Incomplete(ShellError):
    """The text ends inside an if, a loop, a quote: the rest is on its way."""


# -- split -------------------------------------------------------------------------------

def split(text: str) -> list:
    """Commands at newlines and ; – quotes, $(…), `…` and # comments respected."""
    out, cur, i, n = [], [], 0, len(text)
    depth = 0          # $( … ) and ( … )
    quote = None

    def flush():
        s = "".join(cur).strip()
        if s:
            out.append(s)
        cur.clear()

    while i < n:
        c = text[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(text[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
            cur.append(c)
        elif c == "\\" and i + 1 < n:
            if text[i + 1] == "\n":       # a line that goes on
                i += 2
                continue
            cur.append(c + text[i + 1])
            i += 1
        elif c == "(":
            depth += 1
            cur.append(c)
        elif c == ")":
            depth = max(0, depth - 1)
            cur.append(c)
        elif depth:
            cur.append(c)
        elif c == "#" and (not cur or cur[-1] in " \t"):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif c == "\n":
            flush()
        elif c == ";":
            flush()
            if text[i + 1:i + 2] == ";":
                out.append(";;")
                i += 1
        else:
            cur.append(c)
        i += 1
    if quote:
        raise Incomplete(quote)
    flush()
    return out


def _first(seg):
    m = re.match(r"\s*(\S+)\s*(.*)$", seg, re.S)
    return (m.group(1), m.group(2)) if m else ("", "")


_FUNC = re.compile(r"^([A-Za-z_][\w-]*)\s*\(\s*\)\s*(.*)$", re.S)


def items(segments) -> list:
    """Keywords on their own: "then echo hi" -> "then", ("cmd", "echo hi")."""
    out = []
    for seg in segments:
        while seg:
            if seg == ";;":
                out.append(";;")
                break
            w, rest = _first(seg)
            if w in ("then", "do", "else", "{"):
                out.append(w)
                seg = rest
            elif w in ("fi", "done", "esac", "}"):
                out.append(w)
                seg = rest
            elif w in ("if", "elif", "while", "until"):
                out.append(w)
                out.append(("cmd", rest))
                break
            elif w == "for":
                out.append(("for", rest))
                break
            elif w == "case":
                m = re.match(r"(.+?)\s+in\b\s*(.*)$", rest, re.S)
                if not m:
                    raise ShellError("case")
                out.append(("case", m.group(1)))
                seg = m.group(2)            # the first arm may be on the same line
            elif w == "function":
                name, rest = _first(rest)
                name = name.rstrip("()")
                out.append(("func", name))
                rest = re.sub(r"^\(\s*\)\s*", "", rest)
                seg = rest
            elif _FUNC.match(seg):
                m = _FUNC.match(seg)
                out.append(("func", m.group(1)))
                seg = m.group(2)
            else:
                out.append(("cmd", seg))
                break
    return out


# -- read --------------------------------------------------------------------------------

@dataclass
class Cmd:
    text: str


@dataclass
class If:
    branches: list               # [(cond text, [nodes])]
    otherwise: list = None


@dataclass
class Loop:
    cond: str
    body: list
    until: bool = False


@dataclass
class For:
    var: str
    words: str                   # None: "$@"
    body: list


@dataclass
class Case:
    word: str
    arms: list = field(default_factory=list)    # [([patterns], [nodes])]


@dataclass
class Func:
    name: str
    body: list


def read(text: str) -> list:
    toks = items(split(text))
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take(want=None):
        t = peek()
        if t is None:
            raise Incomplete(want or "end")
        if want is not None and t != want:
            raise ShellError(str(t if isinstance(t, str) else t[1]))
        pos[0] += 1
        return t

    def cond():
        t = take()
        if not (isinstance(t, tuple) and t[0] == "cmd") or not t[1].strip():
            raise ShellError("if")
        return t[1]

    def block(stop):
        nodes = []
        while True:
            t = peek()
            if t is None:
                if stop:
                    raise Incomplete(sorted(stop)[0])
                return nodes
            if isinstance(t, str) and t in stop:
                return nodes
            nodes.append(node())

    def node():
        t = take()
        if t == "if":
            branches = [(cond(), None)]
            take("then")
            branches[0] = (branches[0][0], block({"elif", "else", "fi"}))
            otherwise = None
            while True:
                k = take()
                if k == "elif":
                    c = cond()
                    take("then")
                    branches.append((c, block({"elif", "else", "fi"})))
                elif k == "else":
                    otherwise = block({"fi"})
                    take("fi")
                    break
                else:   # fi
                    break
            return If(branches, otherwise)
        if t in ("while", "until"):
            c = cond()
            take("do")
            body = block({"done"})
            take("done")
            return Loop(c, body, t == "until")
        if isinstance(t, tuple) and t[0] == "for":
            m = re.match(r"([A-Za-z_]\w*)(?:\s+in\b\s*(.*))?$", t[1].strip(), re.S)
            if not m:
                raise ShellError("for")
            take("do")
            body = block({"done"})
            take("done")
            return For(m.group(1), m.group(2) if m.group(2) is not None else None, body)
        if isinstance(t, tuple) and t[0] == "case":
            case = Case(t[1].strip())
            while True:
                k = peek()
                if k is None:
                    raise Incomplete("esac")
                if k == "esac":
                    take()
                    return case
                if k == ";;":
                    take()
                    continue
                if not (isinstance(k, tuple) and k[0] == "cmd"):
                    raise ShellError("esac")
                take()
                pats, _, rest = _arm(k[1])
                body = []
                if rest.strip():
                    body.extend(read(rest))
                while peek() not in (";;", "esac"):
                    if peek() is None:
                        raise Incomplete("esac")
                    body.append(node())
                case.arms.append((pats, body))
        if isinstance(t, tuple) and t[0] == "func":
            take("{")
            body = block({"}"})
            take("}")
            return Func(t[1], body)
        if t == "{":
            body = block({"}"})
            take("}")
            return If([("true", body)])
        if isinstance(t, tuple) and t[0] == "cmd":
            return Cmd(t[1])
        raise ShellError(str(t))

    return block(set())


def _arm(text):
    """"a|b) cmd" -> (["a", "b"], ")", "cmd")."""
    quote = None
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "(" and i == 0:
            continue
        elif c == ")":
            pats = text[:i].strip().lstrip("(").strip()
            return [p.strip().strip("'\"") for p in pats.split("|")], ")", text[i + 1:]
    raise ShellError(")")


def plain(nodes) -> bool:
    """Only simple commands: the line can run as it always has."""
    return all(isinstance(n, Cmd) for n in nodes)


def matches(word, patterns) -> bool:
    return any(fnmatch.fnmatchcase(word, p) for p in patterns)


# -- arithmetic --------------------------------------------------------------------------

def arith(expr: str, env: dict) -> int:
    """$(( … )): whole numbers, + - * / % ** < <= > >= == != && || ! and ( ), names are variables."""
    import ast
    src = re.sub(r"\$\{?(\d+|[#?]|[A-Za-z_]\w*)\}?", lambda m: str(_num(env.get(m.group(1), "0"))), expr)
    src = re.sub(r"\b([A-Za-z_]\w*)\b", lambda m: str(_num(env.get(m.group(1), "0"))), src)
    src = src.replace("&&", " and ").replace("||", " or ").replace("!=", "≠").replace("!", " not ").replace("≠", "!=")
    tree = ast.parse(src.strip() or "0", mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return {ast.USub: lambda: -v, ast.UAdd: lambda: v, ast.Not: lambda: int(not v)}[type(n.op)]()
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, (ast.Div, ast.FloorDiv, ast.Mod)) and b == 0:
                raise ShellError("division by 0")
            ops = {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b}
            if type(n.op) in ops:
                return ops[type(n.op)]
            if isinstance(n.op, (ast.Div, ast.FloorDiv)):
                return int(a / b)
            if isinstance(n.op, ast.Mod):
                return a - b * int(a / b)
            if isinstance(n.op, ast.Pow) and abs(b) < 64:
                return a ** b
        if isinstance(n, ast.BoolOp):
            vals = [ev(v) for v in n.values]
            return int(all(vals)) if isinstance(n.op, ast.And) else int(any(vals))
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            a, b = ev(n.left), ev(n.comparators[0])
            return int({ast.Lt: a < b, ast.LtE: a <= b, ast.Gt: a > b, ast.GtE: a >= b,
                        ast.Eq: a == b, ast.NotEq: a != b}[type(n.ops[0])])
        raise ShellError(expr)
    return ev(tree)


def _num(v):
    try:
        return int(str(v).strip() or 0)
    except ValueError:
        return 0
