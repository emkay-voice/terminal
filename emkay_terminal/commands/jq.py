"""A small jq (terminal#9): enough to pick things out of settings and bus messages.

Filters: .  .key  .a.b  ."odd key"  .[n]  .[]  keys  length  values
select(.x == v) (also !=, <, >, <=, >=)  and pipes with |.
-r prints strings without quotes, -c keeps each result on one line.
"""
import json
import re

from . import UsageError, command, options
from .files import _inputs


class JqError(Exception):
    pass


def _split(expr, sep="|"):
    """Split on sep outside quotes and brackets."""
    parts, depth, quote, cur = [], 0, False, ""
    for ch in expr:
        if ch == '"':
            quote = not quote
        elif not quote and ch in "([":
            depth += 1
        elif not quote and ch in ")]":
            depth -= 1
        if ch == sep and not quote and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return parts


_STEP = re.compile(r'\.(?:"((?:[^"\\]|\\.)*)"|([A-Za-z_][\w-]*))|\[(-?\d*)\]|\["((?:[^"\\]|\\.)*)"\]')


def _path(expr, value):
    """Run a path like .a.b[0][] – yields results."""
    if expr == ".":
        yield value
        return
    if not expr.startswith("."):
        raise JqError(expr)
    rest = expr[1:] if expr.startswith(".[") else expr
    values, pos = [value], 0
    while pos < len(rest):
        m = _STEP.match(rest, pos)
        if not m:
            raise JqError(expr)
        key = m.group(1) if m.group(1) is not None else m.group(2)
        if key is None and m.group(4) is not None:
            key = m.group(4)
        nxt = []
        for v in values:
            if key is not None:
                if v is None:
                    nxt.append(None)
                elif isinstance(v, dict):
                    nxt.append(v.get(key))
                else:
                    raise JqError(f"cannot index {type(v).__name__} with \"{key}\"")
            elif m.group(3) == "":
                if isinstance(v, dict):
                    nxt += list(v.values())
                elif isinstance(v, list):
                    nxt += v
                else:
                    raise JqError(f"cannot iterate over {type(v).__name__}")
            else:
                i = int(m.group(3))
                if not isinstance(v, list):
                    raise JqError(f"cannot index {type(v).__name__} with number")
                nxt.append(v[i] if -len(v) <= i < len(v) else None)
        values, pos = nxt, m.end()
    yield from values


_OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<=": lambda a, b: a <= b,
        ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, ">": lambda a, b: a > b}


def _literal(s):
    try:
        return json.loads(s)
    except ValueError:
        raise JqError(s)


def _one(expr, value):
    if expr in ("keys", "keys_unsorted"):
        if isinstance(value, dict):
            yield sorted(value) if expr == "keys" else list(value)
        elif isinstance(value, list):
            yield list(range(len(value)))
        else:
            raise JqError(f"{type(value).__name__} has no keys")
    elif expr == "length":
        yield 0 if value is None else (len(value) if isinstance(value, (dict, list, str)) else abs(value))
    elif expr == "values":
        if value is not None:
            yield value
    elif expr.startswith("select(") and expr.endswith(")"):
        cond = expr[7:-1].strip()
        m = re.match(r"(.+?)\s*(==|!=|<=|>=|<|>)\s*(.+)$", cond)
        if m:
            left, op, right = m.groups()
            for l in _path(left.strip(), value):
                try:
                    if _OPS[op](l, _literal(right.strip())):
                        yield value
                        break
                except TypeError:
                    pass
        else:
            if any(v not in (None, False) for v in _path(cond, value)):
                yield value
    elif expr.startswith("."):
        yield from _path(expr, value)
    else:
        yield _literal(expr)


def run(expr, value):
    values = [value]
    for part in _split(expr):
        values = [r for v in values for r in _one(part or ".", v)]
    return values


@command("jq", group="text", usage="jq [-r] [-c] filter [file…]")
def jq(ctx, args):
    opts, rest = options(args, flags="rc", long={"raw-output": "r", "compact-output": "c"})
    if not rest:
        raise UsageError("filter")
    expr, paths = rest[0], rest[1:]
    status = 0
    for name, text in _inputs(ctx, "jq", paths):
        try:
            docs = [json.loads(text)] if text.strip() else []
        except ValueError:
            # one JSON value per line, like bus listen gives
            docs = []
            for l in text.splitlines():
                l = l.strip()
                if not l:
                    continue
                try:
                    docs.append(json.loads(l))
                except ValueError as e:
                    ctx.err(f"jq: {name or '-'}: {e}")
                    return 2
        for d in docs:
            try:
                for r in run(expr, d):
                    if opts.get("r") and isinstance(r, str):
                        ctx.out(r + "\n")
                    else:
                        ctx.out(json.dumps(r, ensure_ascii=False, indent=None if opts.get("c") else 2) + "\n")
            except JqError as e:
                ctx.err(f"jq: {e}")
                status = 5
    return status or (1 if ctx.failed else 0)
