"""Autostart (terminal#17): ~/.emkay/autostart.sh, run when the assistant starts.

Never on by default: `autostart on` turns it on (a file next to the terminal's
history says so). The Host decides when "started" is – Emkay calls run() once
its skills have loaded; on a real machine `emkay-terminal --autostart` is run
by a small systemd user service after ovos.service, which `autostart on` makes.
What the script writes goes to the log (ologs), as it runs where no one sees it.
"""
import logging
import os

FLAG = os.path.expanduser("~/.local/share/emkay-terminal/autostart-on")
UNIT = os.path.expanduser("~/.config/systemd/user/emkay-terminal-autostart.service")
LOG = logging.getLogger("emkay-terminal.autostart")

TEMPLATE = """# Runs when the assistant starts (emkay-terminal: autostart on / off).
# The terminal's own commands, a line at a time. What it writes goes to the log: ologs autostart
#
# ovos-config set lang da-dk
# ovos-speak "Good morning"
"""


def script_path(home=None) -> str:
    return os.path.join(home or os.path.expanduser("~"), ".emkay", "autostart.sh")


def is_on() -> bool:
    return os.path.exists(FLAG)


def turn(on: bool):
    if on:
        os.makedirs(os.path.dirname(FLAG), exist_ok=True)
        open(FLAG, "w").close()
    elif os.path.exists(FLAG):
        os.remove(FLAG)


def run(host=None, home=None, wait: float = 0) -> int:
    """Run the script now, if autostart is on and there is one; its output to the log.
    wait: seconds to let a `sleep` or a `bus watch` in it finish (the CLI, which
    would otherwise end before them). Returns the last exit status (0 when
    nothing ran). Never raises."""
    path = script_path(home)
    if not is_on() or not os.path.isfile(path):
        return 0
    try:
        from .session import Session
        lines = []

        def write(text):
            lines.append(text)
            *done, rest = "".join(lines).replace("\r\n", "\n").split("\n")
            lines[:] = [rest]
            for line in done:
                if line.strip():
                    LOG.info(line)

        s = Session(write, host=host, history_file=None)
        s.rc = False
        s.colour = False
        s.redraw = lambda: None
        if home:
            s.fs.home = s.fs.cwd = home
        LOG.info("running %s", path)
        with open(path, encoding="utf-8") as f:
            s.run_script(f.read(), keep=True)
        s._next_pipeline()
        if wait:
            import time
            until = time.time() + wait
            while (s.fg is not None or s._queue) and time.time() < until:
                time.sleep(0.2)
            s.stop_fg()
        if lines and lines[0].strip():
            LOG.info(lines[0])
        return int(s.env.get("?", "0") or 0)
    except Exception as e:     # autostart must never stop the assistant
        LOG.error("autostart failed: %r", e)
        return 1


def service_text(exe: str) -> str:
    return (
        "[Unit]\nDescription=Emkay Terminal autostart (~/.emkay/autostart.sh)\n"
        "After=ovos.service\nWants=ovos.service\n\n"
        "[Service]\nType=oneshot\nExecStartPre=/bin/sleep 20\n"
        f"ExecStart={exe} --autostart\n\n"
        "[Install]\nWantedBy=default.target\n"
    )
