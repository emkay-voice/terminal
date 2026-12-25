"""python, download and upload (#7)."""
import pytest

from test_ovos_system import term  # noqa: F401 – the fixture


@pytest.fixture
def t(term):
    run = term.run
    term.run = lambda line: run(line).rsplit("\remkay@", 1)[0]
    return term


def test_python_once(t):
    assert t.run('python -c "print(6*7)"').strip() == "42"
    assert "my-skill.test" in t.run('python -c "print(list(skills))"')
    with open(t.fs.home + "/s.py", "w") as f:
        f.write("import sys\nprint('hi', sys.argv[1])\n")
    assert t.run("python s.py there").strip() == "hi there"
    assert "ZeroDivisionError" in t.run('python -c "1/0"')


def test_python_prompt_with_the_bus(t):
    t.run("python")
    assert t.fg is not None and ">>> " in "".join(t.screen_log)
    t.screen_log.clear()
    t.feed("x = 2 + 3\r")
    t.feed("print(x * 10)\r")
    assert "50" in "".join(t.screen_log)
    t.feed("bus.send('my.test', {'a': 1})\r")
    assert t.host.fake_bus.sent[-1] == ("my.test", {"a": 1})
    t.feed("for i in range(2):\r")
    assert "... " in "".join(t.screen_log)
    t.feed("    print('loop', i)\r\r")
    assert "loop 1" in "".join(t.screen_log)
    t.feed("\x04")
    assert t.fg is None


def test_download_and_upload_through_the_host(t):
    got = {}
    t.host.download = lambda name, data: got.update({name: data}) or True
    with open(t.fs.home + "/a.txt", "w") as f:
        f.write("abc")
    assert "Downloaded a.txt" in t.run("download a.txt")
    assert got == {"a.txt": b"abc"}
    t.host.upload = lambda: [("b.txt", b"hello")]
    assert "Uploaded b.txt" in t.run("upload")
    assert t.run("cat b.txt").strip() == "hello"


def test_download_without_a_browser_says_where(t, monkeypatch):
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    with open(t.fs.home + "/a.txt", "w") as f:
        f.write("abc")
    assert "already on this machine" in t.run("download a.txt")
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 5000 10.0.0.9 22")
    assert "scp" in t.run("download a.txt") and "10.0.0.9" in t.run("download a.txt")


def test_mount_my_folder(t):
    assert "already here" in t.run("mount -p")
    t.host.mount_folder = lambda: "/mnt/music"
    assert "/mnt/music" in t.run("mount -p")
    t.host.mount_folder = lambda: None
    assert "No folder" in t.run("myfolder")


def test_exit_leaves_pythons_prompt():
    # exit() showed a traceback and stayed: InteractiveConsole only lets SystemExit through
    import code

    import pytest

    from emkay_terminal.commands.python import _Exit

    def leave():
        raise _Exit()
    with pytest.raises(SystemExit):
        code.InteractiveConsole({"exit": leave}).push("exit()")
