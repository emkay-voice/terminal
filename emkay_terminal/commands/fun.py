"""Just for fun (terminal#9): fortune, cowsay (Emkay says it), sl (Emkay drives by)."""
import json
import os
import random
import textwrap

from .. import style
from . import App, command

HERE = os.path.dirname(os.path.dirname(__file__))


def _fortunes(lang):
    """locale/fortunes/<lang>.json – in the terminal's language, like its other words."""
    from ..text import codes
    for code in codes(lang):
        try:
            with open(os.path.join(HERE, "locale", "fortunes", f"{code}.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return []


@command("fortune", group="fun")
def fortune(ctx, args):
    lines = _fortunes(ctx.session.lang)
    if lines:
        ctx.out(random.choice(lines) + "\n")
    return 0


FACE = ["╭─────────╮", "│  ◉   ◉  │", "│   ╰─╯   │", "╰─────────╯"]


@command("cowsay", group="fun", usage="cowsay [text…]", aliases=("emkaysay",))
def cowsay(ctx, args):
    text = " ".join(args) if args else (ctx.stdin or "").strip() or "Moo?"
    width = max(10, min(40, ctx.session.cols - 8))
    lines = textwrap.wrap(text, width) or [""]
    w = max(len(l) for l in lines)
    a, o = (style.ACCENT, style.OFF) if ctx.tty else ("", "")
    out = [" " + "_" * (w + 2)]
    if len(lines) == 1:
        out.append(f"< {lines[0].ljust(w)} >")
    else:
        for i, l in enumerate(lines):
            left, right = ("/", "\\") if i == 0 else (("\\", "/") if i == len(lines) - 1 else ("|", "|"))
            out.append(f"{left} {l.ljust(w)} {right}")
    out.append(" " + "-" * (w + 2))
    out.append("     \\")
    out.append("      \\")
    out += [f"       {a}{f}{o}" for f in FACE]
    ctx.out("\n".join(out) + "\n")
    return 0


class _Drive(App):
    """sl: the little face rolls across the screen. Any key stops it."""

    CAR = ["   ╭─────────╮   ", "   │  ◉   ◉  │══╗", "   │   ╰─╯   │  ║", " ══╰─◎─────◎─╯══╝"]

    def __init__(self, ctx):
        self.ctx, self._stop, self.x = ctx, None, None

    def start(self, session):
        self.s = session
        self.x = session.cols
        session.raw("\x1b[?25l\x1b[2J")
        self._stop = self.ctx.host.every(0.06, self.step)

    def step(self):
        s = self.s
        width = len(self.CAR[0])
        if self.x < -width:
            return self.done()
        top = max(0, s.rows // 2 - 2)
        buf = []
        for i, line in enumerate(self.CAR):
            row = " " * s.cols
            if self.x < s.cols:
                start = max(0, self.x)
                part = line[max(0, -self.x):max(0, s.cols - self.x)]
                row = (" " * start + part + " ").ljust(s.cols)[:s.cols]
            buf.append(f"\x1b[{top + i + 1};1H{style.ACCENT}{row}{style.OFF}")
        s.raw("".join(buf))
        self.x -= 1

    def done(self):
        if self._stop:
            self._stop()
            self._stop = None
            self.s.raw("\x1b[2J\x1b[H\x1b[?25h")
            self.s.app_done(0)

    def key(self, key):
        self.done()


@command("sl", group="fun")
def sl(ctx, args):
    return _Drive(ctx)
