"""`emkay-terminal` – the terminal on a real machine (Emkay Home, raspOVOS, a PC with OVOS).

The same Session as in Emkay's browser, with the machine's own tty as the window.
"""
import os
import shutil
import signal
import sys


def main(argv=None):
    import argparse
    from . import Session, __version__

    ap = argparse.ArgumentParser(prog="emkay-terminal", description="A terminal into the OpenVoiceOS on this machine.")
    ap.add_argument("--lang", help="the terminal's language (default: OVOS' own)")
    ap.add_argument("--version", action="version", version=f"emkay-terminal {__version__}")
    ap.add_argument("-c", dest="command", help="run one command line and exit")
    args = ap.parse_args(argv)

    out = sys.stdout

    def write(text):
        out.write(text)
        out.flush()

    if args.command is not None or not sys.stdin.isatty():
        return _batch(args, write)

    import termios
    import tty

    size = shutil.get_terminal_size()
    session = Session(write, lang=args.lang, cols=size.columns, rows=size.lines)
    signal.signal(signal.SIGWINCH, lambda *_: session.resize(*shutil.get_terminal_size()))
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        session.start()
        while not session.closed:
            data = os.read(fd, 4096)
            if not data:
                break
            session.feed(data.decode("utf-8", errors="replace"))
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        write("\n")
    return 0


def _batch(args, write):
    """No tty (a pipe, or -c): run the lines and print what they write, no prompt or welcome."""
    from . import Session
    session = Session(lambda text: write(text.replace("\r\n", "\n")), lang=args.lang, history_file=None)
    lines = [args.command] if args.command is not None else sys.stdin.read().splitlines()
    session.redraw = lambda: None
    session.colour = sys.stdout.isatty()
    for line in lines:
        session.run_line(line)
    return int(session.env.get("?", "0") or 0)


if __name__ == "__main__":
    sys.exit(main())
