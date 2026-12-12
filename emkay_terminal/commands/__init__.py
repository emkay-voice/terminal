"""The commands, and how one is made.

A command is a function `fn(ctx, args)` registered with @command. It writes
with ctx.out (which may go on down a pipe) and ctx.err (always to the
screen), reads piped input from ctx.stdin, and returns:

  - an exit status (0 or None for success), or
  - a Stream – output that keeps coming (tail -f, bus listen) until Ctrl+C, or
  - an App – something that takes over the screen and the keys (less, nano).
"""
from dataclasses import dataclass

REGISTRY = {}


@dataclass
class Command:
    name: str
    fn: callable
    group: str = "other"
    usage: str = ""
    aliases: tuple = ()


def command(name, group="other", usage="", aliases=()):
    def wrap(fn):
        cmd = Command(name, fn, group, usage or name, tuple(aliases))
        REGISTRY[name] = cmd
        for a in aliases:
            REGISTRY[a] = cmd
        return fn
    return wrap


class Stream:
    """Output that keeps coming until stop(). start(emit) begins it; emit(text) writes."""

    def start(self, emit):
        raise NotImplementedError

    def stop(self):
        pass


class App:
    """Takes over the screen and the keys until it calls session.app_done()."""

    def start(self, session):
        raise NotImplementedError

    def key(self, key: str):
        pass

    def resize(self, cols: int, rows: int):
        pass


class UsageError(Exception):
    """Wrong options: the command's usage is shown."""


def options(args, flags="", values="", long=None):
    """Split args into (options, operands).

    flags: letters that are on/off (-l -a, or -la); values: letters that take
    a value (-n 5, -n5). long maps --names to a letter. A plain number like
    -20 counts as -n 20 when "n" is in values (head -20).
    """
    long = long or {}
    opts, rest, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            rest += args[i + 1:]
            break
        if a.startswith("--") and len(a) > 2:
            name, _, val = a[2:].partition("=")
            letter = long.get(name)
            if not letter:
                raise UsageError(a)
            if letter in values:
                if not val:
                    i += 1
                    if i >= len(args):
                        raise UsageError(a)
                    val = args[i]
                opts[letter] = val
            else:
                opts[letter] = True
        elif a.startswith("-") and len(a) > 1:
            if a[1:].isdigit() and "n" in values:
                opts["n"] = a[1:]
            else:
                j = 1
                while j < len(a):
                    c = a[j]
                    if c in values:
                        val = a[j + 1:]
                        if not val:
                            i += 1
                            if i >= len(args):
                                raise UsageError(a)
                            val = args[i]
                        opts[c] = val
                        break
                    if c not in flags:
                        raise UsageError(a)
                    opts[c] = True
                    j += 1
        else:
            rest.append(a)
        i += 1
    return opts, rest


def load_builtin():
    from . import core, emkay, files, ovos, system  # noqa: F401  (they register themselves)
