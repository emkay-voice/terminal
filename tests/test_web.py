"""emkay_terminal.web: who may open a terminal (tokens, --until), and the window's files."""
import time
from pathlib import Path

from emkay_terminal import web


def test_a_token_works_once(tmp_path):
    f = tmp_path / "tokens"
    f.write_text("abc\ndef\n")
    assert web.take(str(f), "abc")
    assert not web.take(str(f), "abc")
    assert f.read_text() == "def\n"
    assert not web.take(str(f), "")
    assert not web.take(str(tmp_path / "none"), "def")


def test_until(tmp_path):
    f = tmp_path / "until"
    assert web.on(None)
    assert not web.on(str(f))
    f.write_text(f"{time.time() + 60}\n")
    assert web.on(str(f))
    f.write_text(f"{time.time() - 1}\n")
    assert not web.on(str(f))


def test_the_window_is_in_the_package():
    for name in ("terminal.html", "terminal.js", "terminal.css", "terminal.svg",
                 "xterm/xterm.mjs", "xterm/xterm.css", "xterm/addon-fit.mjs", "xterm/addon-web-links.mjs"):
        assert (web.HERE / name).is_file(), name
