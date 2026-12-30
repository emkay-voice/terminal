"""`emkay-terminal` – the terminal on a real machine (Emkay Home, raspOVOS, a PC with OVOS).

The same Session as in Emkay's browser, with the machine's own tty as the window.
"""
import os
import shutil
import signal
import sys
import time


def main(argv=None):
    import argparse
    from . import Session, __version__

    ap = argparse.ArgumentParser(prog="emkay-terminal", description="A terminal into the OpenVoiceOS on this machine.")
    ap.add_argument("--lang", help="the terminal's language (default: OVOS' own)")
    ap.add_argument("--version", action="version", version=f"emkay-terminal {__version__}")
    ap.add_argument("-c", dest="command", help="run one command line and exit")
    ap.add_argument("--norc", action="store_true", help="don't run ~/.emkayrc at start")
    ap.add_argument("--autostart", action="store_true", help="run ~/.emkay/autostart.sh (if autostart is on) and exit")
    ap.add_argument("script", nargs="?", help="a script to run (#!/usr/bin/env emkay-terminal)")
    ap.add_argument("args", nargs=argparse.REMAINDER, help="the script's arguments")
    args = ap.parse_args(argv)

    out = sys.stdout
    if args.autostart:
        import logging
        from . import autostart
        logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
        return autostart.run(wait=600)

    def write(text):
        out.write(text)
        out.flush()

    if args.script is not None or args.command is not None or not sys.stdin.isatty():
        return _batch(args, write)

    import termios
    import tty

    size = shutil.get_terminal_size()
    session = Session(write, lang=args.lang, cols=size.columns, rows=size.lines)
    session.rc = not args.norc
    _start_here(session)
    signal.signal(signal.SIGWINCH, lambda *_: session.resize(*shutil.get_terminal_size()))
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    session.host.tty = (fd, saved)   # an installed program gets it back as it was (terminal#49)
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
    if args.script is not None:
        import shlex
        lines = ["sh " + " ".join(shlex.quote(os.path.abspath(a) if i == 0 else a)
                                  for i, a in enumerate([args.script] + args.args))]
    else:
        lines = [args.command] if args.command is not None else sys.stdin.read().splitlines()
    session.redraw = lambda: None
    _start_here(session)
    session.colour = sys.stdout.isatty()
    try:
        for line in lines:
            session.run_line(line)
            while (session.fg is not None or session._queue) and not session.closed:
                time.sleep(0.05)        # a sleep, an ovos-ask: the next line, and the exit status, wait for it
    except KeyboardInterrupt:
        session.stop_fg()
        return 130
    return int(session.env.get("?", "0") or 0)


def _start_here(session):
    """On a real machine the terminal starts in the folder it was started from, as a shell does."""
    session.host.name = os.environ.get("EMKAY_TERMINAL_NAME") or session.host.name
    here = os.getcwd()
    if session.fs.isdir(here):
        session.fs.cwd = here


if __name__ == "__main__":
    sys.exit(main())
