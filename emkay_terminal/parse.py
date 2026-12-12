"""A command line into what to run: `a | b > f; c && d`.

Small on purpose – the built-in commands, quotes, backslashes, `$VAR`, `~`,
globs, pipes, `>`/`>>`, `;` and `&&`. No subshells, no background jobs.
"""
from dataclasses import dataclass, field

GLOB = set("*?[")


@dataclass
class Word:
    text: str
    glob: bool = False     # has an unquoted * ? [
    tilde: bool = False    # starts with an unquoted ~


@dataclass
class Pipeline:
    stages: list = field(default_factory=list)   # [[Word]]
    out: Word = None
    append: bool = False
    then: str = ";"        # how the next pipeline follows: ";" or "&&"


class ParseError(ValueError):
    pass


def tokens(line: str, env: dict) -> list:
    """Words and operators ("|", ">", ">>", ";", "&&")."""
    out, i, n = [], 0, len(line)
    cur, quoted_any, glob, tilde, started = [], False, False, False, False

    def flush():
        nonlocal cur, quoted_any, glob, tilde, started
        if started:
            out.append(Word("".join(cur), glob, tilde))
        cur, quoted_any, glob, tilde, started = [], False, False, False, False

    while i < n:
        c = line[i]
        if c in " \t":
            flush()
        elif c == "#" and not started:
            break
        elif c == "|":
            flush()
            out.append("|")
        elif c == ";":
            flush()
            out.append(";")
        elif c == "&" and line[i + 1:i + 2] == "&":
            flush()
            out.append("&&")
            i += 1
        elif c == ">":
            flush()
            if line[i + 1:i + 2] == ">":
                out.append(">>")
                i += 1
            else:
                out.append(">")
        elif c == "\\":
            started = True
            if i + 1 < n:
                cur.append(line[i + 1])
                i += 1
        elif c == "'":
            started = True
            j = line.find("'", i + 1)
            if j < 0:
                raise ParseError("'")
            cur.append(line[i + 1:j])
            i = j
        elif c == '"':
            started = True
            j = i + 1
            while j < n and line[j] != '"':
                if line[j] == "\\" and j + 1 < n and line[j + 1] in '"\\$':
                    cur.append(line[j + 1])
                    j += 2
                    continue
                if line[j] == "$":
                    name, j = _var(line, j + 1)
                    cur.append(env.get(name, "") if name else "$")
                    continue
                cur.append(line[j])
                j += 1
            if j >= n:
                raise ParseError('"')
            i = j
        elif c == "$":
            name, j = _var(line, i + 1)
            started = True
            cur.append(env.get(name, "") if name else "$")
            i = j - 1
        else:
            if not started and c == "~":
                tilde = True
            if c in GLOB:
                glob = True
            started = True
            cur.append(c)
        i += 1
    flush()
    return out


def _var(line, j):
    """A variable name at line[j:] – NAME, {NAME}, a number, ? @ or # – and where it ends."""
    if j < len(line) and line[j] == "{":
        k = line.find("}", j)
        if k < 0:
            raise ParseError("${")
        return line[j + 1:k], k + 1
    if j < len(line) and line[j] in "?@#":           # $? $@ $#
        return line[j], j + 1
    k = j
    while k < len(line) and (line[k].isalnum() or line[k] == "_"):
        k += 1
    return line[j:k], k


def parse(line: str, env: dict) -> list:
    """[Pipeline] for a command line."""
    pipes, cur, stage = [], Pipeline(), []
    toks = tokens(line, env)
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok == "|":
            if not stage:
                raise ParseError("|")
            cur.stages.append(stage)
            stage = []
        elif tok in (">", ">>"):
            if i + 1 >= len(toks) or not isinstance(toks[i + 1], Word):
                raise ParseError(tok)
            cur.out, cur.append = toks[i + 1], tok == ">>"
            i += 1
        elif tok in (";", "&&"):
            if stage:
                cur.stages.append(stage)
            if not cur.stages:
                if tok == "&&":
                    raise ParseError(tok)
            else:
                cur.then = tok
                pipes.append(cur)
            cur, stage = Pipeline(), []
        else:
            stage.append(tok)
        i += 1
    if stage:
        cur.stages.append(stage)
    elif cur.stages:
        raise ParseError("|")
    if cur.stages:
        pipes.append(cur)
    return pipes
