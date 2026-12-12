"""The terminal's commands and pictures, for the manual (emkay-voice/manual).

    python -m emkay_terminal.docs commands [--lang en] [--links DIR/]   the command list, as Markdown
    python -m emkay_terminal.docs man OUTDIR [--lang en]   every command's man page, as OUTDIR/<name>.md
    python -m emkay_terminal.docs shot OUT.svg KEYS…      a picture of the terminal (needs pyte)

The list is made from the same words as `help` and `man`, so the manual and the
terminal can't drift apart. A picture runs a terminal on a made-up Emkay (the
same every time), types KEYS – a line ends with \\r, a key like Ctrl+X is \\x18 – and
draws the screen as an SVG.
"""
import html
import os
import re
import sys
import tempfile
import time

from .host import Host


# -- the command list ---------------------------------------------------------------------

def page_name(name):
    """A command's page: its name, when that is a safe file name (not `[` or `.`)."""
    return name if re.fullmatch(r"[a-z0-9][a-z0-9_+-]*", name) else None


def _commands(lang):
    from .commands import REGISTRY, load_builtin
    from .text import Texts
    load_builtin()
    seen, out = set(), []
    for cmd in REGISTRY.values():
        if cmd.name in seen or cmd.group == "plugins":
            continue
        seen.add(cmd.name)
        out.append(cmd)
    return out, Texts(lang)


def man_markdown(cmd, t) -> str:
    """`man <command>` as a Markdown page – the same words, for the manual (terminal/<name>.md)."""
    from .commands import REGISTRY
    from .commands.core import describe
    from .commands.helpdata import EXAMPLES, SEE_ALSO
    out = [f"# {cmd.name}", "", f"**{cmd.name}** – {describe(t, cmd)}", ""]
    if cmd.aliases:
        out += [t("man.aliases_line", names=", ".join(f"`{a}`" for a in cmd.aliases))
                if t.has("man.aliases_line") else "Also: " + ", ".join(f"`{a}`" for a in cmd.aliases), ""]
    out += [f"## {t('man.synopsis')}", "", "```", cmd.usage, "```", ""]
    if t.has("about." + cmd.name):
        out += [f"## {t('man.description')}", ""] + [p + "\n" for p in t("about." + cmd.name).split("\n")]
    if t.has("more." + cmd.name):
        out += [f"## {t('man.options')}", "", "```", t("more." + cmd.name), "```", ""]
    if EXAMPLES.get(cmd.name):
        out += [f"## {t('man.examples')}", "", "```"] + EXAMPLES[cmd.name] + ["```", ""]
    see = []
    for name in SEE_ALSO.get(cmd.name, []):
        other = REGISTRY.get(name)
        if other and page_name(other.name):
            see.append(f"[{name}]({other.name}.md)")
    if see:
        out += [f"## {t('man.see_also')}", "", ", ".join(see), ""]
    out += ["---", "", "[← The terminal's chapter](../15-terminal.md) · in the terminal: `man " + cmd.name + "`", ""]
    return "\n".join(out)


def write_man_pages(outdir, lang="en"):
    """Every command's page into outdir; pages of commands that are gone are taken away."""
    cmds, t = _commands(lang)
    os.makedirs(outdir, exist_ok=True)
    keep = set()
    for cmd in cmds:
        name = page_name(cmd.name)
        if not name:
            continue
        keep.add(name + ".md")
        with open(os.path.join(outdir, name + ".md"), "w", encoding="utf-8") as f:
            f.write(man_markdown(cmd, t))
    for old in os.listdir(outdir):
        if old.endswith(".md") and old not in keep:
            os.remove(os.path.join(outdir, old))
    return len(keep)


def commands_markdown(lang="en", links=None) -> str:
    from .commands import REGISTRY, load_builtin
    from .commands.core import GROUPS, describe
    from .commands.helpdata import EXAMPLES
    from .text import Texts
    load_builtin()
    t = Texts(lang)
    groups, seen = {}, set()
    for cmd in REGISTRY.values():
        if cmd.name in seen or cmd.group == "plugins":
            continue
        seen.add(cmd.name)
        groups.setdefault(cmd.group, []).append(cmd)
    out = []
    for g in sorted(groups, key=lambda g: GROUPS.index(g) if g in GROUPS else len(GROUPS)):
        out += [f"#### {t('group.' + g)}", "", "| Command | What it does | For example |", "|---|---|---|"]
        for cmd in sorted(groups[g], key=lambda c: c.name):
            name = f"`{cmd.name}`"
            if links and page_name(cmd.name):
                name = f"[{name}]({links}{cmd.name}.md)"
            name += (" (" + ", ".join(f"`{a}`" for a in cmd.aliases) + ")" if cmd.aliases else "")
            ex = EXAMPLES.get(cmd.name, [""])[0]
            out.append(f"| {name} | {describe(t, cmd)} | {('`' + ex.replace('|', '&#124;') + '`') if ex else ''} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


# -- a made-up Emkay, for pictures --------------------------------------------------------

SKILLS = ["ovos-skill-date-time.openvoiceos", "ovos-skill-weather.openvoiceos", "ovos-skill-jokes.openvoiceos",
          "ovos-skill-hello-example.emkay-voice", "ovos-skill-math-teacher.emkay-voice",
          "ovos-skill-karaoke.emkay-voice", "ovos-skill-hygge.emkay-voice", "ovos-skill-timer.openvoiceos"]


DEMO_SKILL = '''"""Says hello – the smallest skill there is."""
from ovos_workshop.decorators import intent_handler
from ovos_workshop.skills import OVOSSkill


class HelloSkill(OVOSSkill):
    @intent_handler("hello.intent")
    def handle_hello(self, message):
        # one of the lines in locale/<lang>/hello.dialog, said out loud
        self.speak_dialog("hello")
        self.log.info("said hello %d times", 1)
'''


class _Bus:
    def __init__(self):
        self.fns = []

    def send(self, t, data=None, context=None):
        self.deliver(t, data or {})
        if t == "recognizer_loop:utterance":
            self.deliver("ovos-skill-date-time.openvoiceos:handle_query_time.intent_handler.start",
                         {"name": "TimeSkill.handle_query_time"})
            self.deliver("speak", {"utterance": "It's twenty past two."})
            self.deliver("ovos.utterance.handled", {})

    def deliver(self, t, data):
        for fn in list(self.fns):
            fn({"type": t, "data": data, "context": {}})

    def listen(self, fn):
        self.fns.append(fn)
        return lambda: fn in self.fns and self.fns.remove(fn)


class DemoHost(Host):
    name = "app"
    profile = "full"

    def __init__(self, root):
        super().__init__("en")
        self._root = root
        self._b = _Bus()
        self.started = time.time() - 3 * 3600 - 17 * 60
        for sid in SKILLS:
            pkg = os.path.join(root, "site", sid.split(".")[0].replace("-", "_"))
            os.makedirs(os.path.join(pkg, "locale", "en-us"), exist_ok=True)
            with open(os.path.join(pkg, "__init__.py"), "w") as f:
                f.write(DEMO_SKILL)
            with open(os.path.join(pkg, "locale", "en-us", "hello.dialog"), "w") as f:
                f.write("Hello there\nHi, nice to see you\n")

    def version(self):
        return "Emkay 2026.12 · build 5123"

    def skill_dirs(self):
        return {sid: os.path.join(self._root, "site", sid.split(".")[0].replace("-", "_")) for sid in SKILLS}

    def bus(self):
        return self._b

    def device(self):
        return {"platform": "Chrome on Linux", "cores": 8,
                "memory": {"python": {"total": 4 << 30, "used": 1610 << 20, "note": "WebAssembly"},
                           "page": {"total": 4 << 30, "used": 702 << 20}},
                "storage": [{"name": "Emkay", "total": 60 << 30, "used": 1870 << 20}]}

    def processes(self):
        return [{"pid": i + 1, "name": n, "what": w, "since": self.started}
                for i, (n, w) in enumerate([("ovos", "skills and intents"), ("ovos-audio", "speech and sound"),
                                            ("ovos-listener", "wake word and listening"), ("ovos-phal", "the device")])]

    def services(self):
        return [{"name": n, "active": True, "since": self.started}
                for n in ("ovos", "ovos-audio", "ovos-listener", "ovos-phal", "ovos-gui")]

    def logs(self, lines=200):
        return ["2026-12-12 14:02:11 - ovos - skill_manager:_load_skill:412 - INFO - Loaded ovos-skill-jokes.openvoiceos",
                "2026-12-12 14:02:13 - ovos - intent_service:handle_utterance:233 - INFO - Parsing utterance: what time is it",
                "2026-12-12 14:02:13 - ovos - adapt:match:88 - DEBUG - matched handle_query_time"][-lines:]

    def every(self, seconds, fn):
        return lambda: None


# -- pictures -----------------------------------------------------------------------------

_COLOURS = {"black": "#000000", "red": "#ff5f5f", "green": "#5fd787", "brown": "#ffd75f", "yellow": "#ffd75f",
            "blue": "#00afff", "magenta": "#d787d7", "cyan": "#5fd7d7", "white": "#e6e6e6", "default": "#e6e6e6"}


def _colour(c):
    if c in _COLOURS:
        return _COLOURS[c]
    if isinstance(c, str) and len(c) == 6:
        return "#" + c
    return _COLOURS["default"]


def shot(path, keys, cols=80, rows=24, lang="en"):
    import pyte
    from .overlay import Overlay
    from .session import Session
    screen = pyte.Screen(cols, rows)
    stream = pyte.Stream(screen)
    root = tempfile.mkdtemp()
    host = DemoHost(root)
    s = Session(lambda text: stream.feed(text), host=host, lang=lang, cols=cols, rows=rows,
                overlay=Overlay(os.path.join(root, "ov")), history_file=None)
    s.fs.home = s.fs.cwd = root
    s.env["HOME"] = root
    s.rc = False
    s.start()
    for k in keys:
        s.feed(k.encode().decode("unicode_escape"))
    w, h = 9, 19
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{cols * w + 24}" height="{rows * h + 24}" '
           f'font-family="DejaVu Sans Mono, Menlo, Consolas, monospace" font-size="15">',
           f'<rect width="100%" height="100%" rx="8" fill="#000000"/>']
    for y in range(rows):
        line = screen.buffer[y]
        x = 0
        while x < cols:
            ch = line[x]
            key = (ch.fg, ch.bold, ch.reverse)
            run = ch.data
            x2 = x + 1
            while x2 < cols and (line[x2].fg, line[x2].bold, line[x2].reverse) == key:
                run += line[x2].data
                x2 += 1
            fg, bold, rev = key
            colour = _colour(fg)
            if rev:   # reversed: a light bar with dark letters (nano's title)
                out.append(f'<rect x="{12 + x * w}" y="{12 + y * h}" width="{(x2 - x) * w}" height="{h}" fill="{colour}"/>')
                colour = "#000000"
            if run.strip():
                weight = ' font-weight="bold"' if bold else ""
                out.append(f'<text x="{12 + x * w}" y="{12 + (y + 1) * h - 5}" fill="{colour}"{weight} '
                           f'xml:space="preserve">{html.escape(run if rev else run.rstrip())}</text>')
            x = x2
    out.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    lang = argv[argv.index("--lang") + 1] if "--lang" in argv else "en"
    if argv[:1] == ["commands"]:
        links = argv[argv.index("--links") + 1] if "--links" in argv else None
        sys.stdout.write(commands_markdown(lang, links))
        return 0
    if argv[:1] == ["man"] and len(argv) >= 2:
        print(f"{write_man_pages(argv[1], lang)} pages in {argv[1]}")
        return 0
    if argv[:1] == ["shot"] and len(argv) >= 2:
        shot(argv[1], argv[2:])
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
