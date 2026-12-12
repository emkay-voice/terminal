"""Colours and the welcome – the same as Emkay Home's installer (install/home.sh)."""

ACCENT = "\x1b[38;5;39m"
OK = "\x1b[38;5;78m"
BAD = "\x1b[38;5;203m"
WARN = "\x1b[38;5;221m"
DIM = "\x1b[38;5;245m"
BOLD = "\x1b[1m"
OFF = "\x1b[0m"


def banner(t, title: str = "E M K A Y   T E R M I N A L", face: bool = True) -> str:
    """The little Emkay face, with the title and the tagline beside it (the Host says which, terminal#12)."""
    a, o = ACCENT, OFF
    if not face:
        return f"\n  {BOLD}{title}{o}\n  {DIM}{t('tagline')}{o}\n\n"
    return (
        "\n"
        f"  {a}╭─────────╮{o}\n"
        f"  {a}│  ◉   ◉  │{o}    {BOLD}{title}{o}\n"
        f"  {a}│   ╰─╯   │{o}    {DIM}{t('tagline')}{o}\n"
        f"  {a}╰─────────╯{o}\n\n"
    )


def ok(text: str) -> str:
    return f"  {OK}✓{OFF} {text}\n"


def note(text: str) -> str:
    return f"  {DIM}•{OFF} {text}\n"


def warn(text: str) -> str:
    return f"  {WARN}!{OFF} {text}\n"


def bad(text: str) -> str:
    return f"  {BAD}✗{OFF} {text}\n"
