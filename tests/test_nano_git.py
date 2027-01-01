"""nano (#5), git over GitHub's API, emkay skills load/reload and pip (#14)."""
import json
import re

import pytest

from emkay_terminal import Session
from emkay_terminal.commands import git as gitmod
from emkay_terminal.host import Host
from emkay_terminal.overlay import Overlay

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class FakeHost(Host):
    name = "test"

    def __init__(self, skills):
        super().__init__("en")
        self._skills, self.loads, self.installs = skills, [], []

    def skill_dirs(self):
        return dict(self._skills)

    def version(self):
        return "Test"

    def load_skill(self, folder):
        self.loads.append(("load", folder))
        return {"ok": True, "skill_id": "hello.test", "seconds": 1.5, "intents": ["hello.intent"], "problems": []}

    async def reload_skill(self, skill_id):      # a coroutine, as Emkay's Host answers
        self.loads.append(("reload", skill_id))
        return {"ok": False, "skill_id": skill_id, "problems": ["SyntaxError: invalid syntax"]}

    def pip(self, sub, packages):
        self.installs.append((sub, packages))
        return {"ok": True}


@pytest.fixture
def term(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    skill = tmp_path / "site" / "my_skill"
    skill.mkdir(parents=True)
    (skill / "a.dialog").write_text("one\ntwo\n")
    screen = []
    s = Session(screen.append, host=FakeHost({"my-skill.test": str(skill)}), lang="en",
                overlay=Overlay(str(tmp_path / "ov")), history_file=None)
    s.fs.home = s.fs.cwd = str(tmp_path)

    def run(line):
        screen.clear()
        s.feed(line + "\r")
        out = ANSI.sub("", "".join(screen)).replace("\r\n", "\n")
        return out.split("\n", 1)[1] if "\n" in out else out
    s.run, s.screen_log, s.tmp = run, screen, tmp_path
    return s


def test_nano_edit_save_exit(term):
    (term.tmp / "notes.txt").write_text("hello\nworld\n")
    term.run("nano notes.txt")
    assert term.fg is not None
    term.feed("\x05")          # end of line
    term.feed(" there")
    term.feed("\x1b[B")        # down
    term.feed("\x0b")          # cut "world"
    term.feed("\x13")          # save
    assert (term.tmp / "notes.txt").read_text() == "hello there\n"
    term.feed("\x18")          # exit
    assert term.fg is None


def test_nano_asks_before_losing_changes(term):
    term.run("nano new.txt")
    term.feed("abc")
    term.feed("\x18")
    assert term.fg is not None and term.fg.prompt
    term.feed("j")             # Danish yes
    assert (term.tmp / "new.txt").read_text() == "abc\n" and term.fg is None


def test_nano_hints_reload_for_a_skill(term):
    term.run("nano /opt/emkay/skills/my-skill.test/a.dialog")
    term.feed("x\x13")
    term.screen_log.clear()
    term.feed("\x18")
    assert "emkay skills reload my-skill.test" in ANSI.sub("", "".join(term.screen_log))


def test_nano_colours_by_kind_of_file(term):
    (term.tmp / "s.py").write_text('def hi():\n    """two\n    lines"""\n    return 1  # one\n')
    term.screen_log.clear()
    term.run("nano s.py")
    raw = "".join(term.screen_log)
    assert term.fg.syntax == "python"
    assert "\x1b[38;5;170mdef\x1b[0m" in raw                       # a keyword
    assert "\x1b[38;5;114m    lines\"\"\"\x1b[0m" in raw            # still inside the string
    assert "\x1b[38;5;245m# one\x1b[0m" in raw                      # a comment
    term.feed("\x18")
    (term.tmp / "x.intent").write_text("(hi|hello) {name}\n")
    term.screen_log.clear()
    term.run("nano x.intent")
    assert "\x1b[38;5;39m{name}\x1b[0m" in "".join(term.screen_log)
    term.feed("\x18")
    term.run("nano -Y none s.py")
    assert term.fg.syntax is None
    term.feed("\x18")
    assert "cobol" in term.run("nano -Y cobol s.py") and term.fg is None


def test_nano_search(term):
    (term.tmp / "s.txt").write_text("alpha\nbeta\ngamma\n")
    term.run("nano s.txt")
    term.feed("\x06")          # ^F
    term.feed("gam\r")
    assert term.fg.y == 2
    term.feed("\x18")


# -- git -------------------------------------------------------------------------------------

def fake_github(monkeypatch, files, sha="c0ffee1234567"):
    tree = {p: gitmod.blob_sha(d) for p, d in files.items()}

    def get(url, raw=False):
        if raw:
            path = url.split(f"/{fake_github.sha}/", 1)[1]
            return fake_github.files[path]
        if url.endswith("/repos/me/hello"):
            return {"default_branch": "main"}
        if "/commits/main" in url:
            return {"sha": fake_github.sha}
        if "/git/trees/" in url:
            return {"tree": [{"path": p, "type": "blob", "sha": gitmod.blob_sha(d)} for p, d in fake_github.files.items()]}
        if "/commits?sha=main" in url:
            return [{"sha": fake_github.sha, "commit": {"message": "Hello\n\nmore", "author": {"name": "Me", "date": "2026-12-12T10:00:00Z"}}}]
        raise gitmod.GitError("404")
    fake_github.files, fake_github.sha = dict(files), sha
    monkeypatch.setattr(gitmod, "_get", get)
    return tree


def test_git_clone_status_diff_pull(term, monkeypatch):
    fake_github(monkeypatch, {"__init__.py": b"x = 1\n", "locale/en-us/hi.dialog": b"hi\n"})
    out = term.run("git clone github.com/me/hello")
    assert "Cloned me/hello (2 files, main at c0ffee1)" in out
    assert (term.tmp / "hello" / "locale" / "en-us" / "hi.dialog").read_text() == "hi\n"
    term.run("cd hello")
    assert "Nothing changed since." in term.run("git status")
    (term.tmp / "hello" / "locale" / "en-us" / "hi.dialog").write_text("hi there\n")
    (term.tmp / "hello" / "new.txt").write_text("n\n")
    out = term.run("git status")
    assert "changed: locale/en-us/hi.dialog" in out and "new: new.txt" in out
    assert "+hi there" in term.run("git diff")
    assert "Hello" in term.run("git log")
    # GitHub moves on: one file changed there only, one on both sides
    fake_github.files = {"__init__.py": b"x = 2\n", "locale/en-us/hi.dialog": b"hello\n"}
    fake_github.sha = "beef0000000000"
    out = term.run("git pull")
    assert "1 file(s) updated" in out and "Changed on both sides: locale/en-us/hi.dialog" in out
    assert (term.tmp / "hello" / "__init__.py").read_text() == "x = 2\n"
    assert (term.tmp / "hello" / "locale" / "en-us" / "hi.dialog").read_text() == "hi there\n"
    assert (term.tmp / "hello" / "locale" / "en-us" / "hi.dialog.remote").read_text() == "hello\n"


def test_git_asks_again_when_github_answers_503(monkeypatch):
    waited, answers = [], [(503, b""), (503, b""), (200, b"x = 1\n")]
    monkeypatch.setattr(gitmod.time, "sleep", waited.append)
    monkeypatch.setattr(gitmod, "_ask", lambda url: answers.pop(0))
    assert gitmod._get("https://example.org/a.py", raw=True) == b"x = 1\n"
    assert waited == [2, 5]


def test_git_gives_up_when_github_stays_down(monkeypatch):
    waited = []
    monkeypatch.setattr(gitmod.time, "sleep", waited.append)
    monkeypatch.setattr(gitmod, "_ask", lambda url: (503, b""))
    with pytest.raises(gitmod.GitError, match="503"):
        gitmod._get("https://example.org/a.py", raw=True)
    assert waited == list(gitmod.WAITS)


def test_git_asks_once_for_what_is_not_there(monkeypatch):
    waited = []
    monkeypatch.setattr(gitmod.time, "sleep", waited.append)
    monkeypatch.setattr(gitmod, "_ask", lambda url: (404, b""))
    with pytest.raises(gitmod.GitError, match="404"):
        gitmod._get("https://example.org/a.py", raw=True)
    assert waited == []


def test_git_outside_and_unknown(term, monkeypatch):
    fake_github(monkeypatch, {})
    assert "Not in a folder cloned with git clone." in term.run("git status")
    assert "isn't here yet" in term.run("git push")
    assert "Only GitHub for now" in term.run("git clone https://gitlab.com/a/b/c")


def test_load_reload_and_pip(term, monkeypatch):
    fake_github(monkeypatch, {"__init__.py": b"x = 1\n"})
    term.run("git clone github.com/me/hello")
    out = term.run("emkay skills load hello")
    assert "hello.test loaded in 1.5 s – 1 intents" in out
    assert term.host.loads[-1] == ("load", str(term.tmp / "hello"))
    # a coroutine: run it the way Emkay's event loop would
    import asyncio
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    term.run("emkay skills reload my-skill.test")
    loop.run_until_complete(asyncio.sleep(0.01))
    assert ("reload", "my-skill.test") in term.host.loads
    assert term.fg is None
    loop.close()
    # pip: a clean clone installs its commit
    term.run("pip install hello")
    assert term.host.installs[-1] == ("install", ["git+https://github.com/me/hello@c0ffee1234567"])
    (term.tmp / "hello" / "__init__.py").write_text("x = 3\n")
    assert "has changes" in term.run("pip install hello")


def test_pip_shows_its_own_lines(term):
    """pip in the terminal says what real pip says, as it comes (#67)."""
    def pip(sub, packages, say=None):
        say("Collecting hello==1.0")
        say("  Downloaded hello-1.0-py3-none-any.whl (3 kB)")
        say("Successfully installed hello-1.0")
        return {"ok": True}
    term.host.pip = pip
    out = term.run("pip install hello")
    assert "Collecting hello==1.0" in out
    assert "Downloaded hello-1.0" in out
    assert out.index("Collecting") < out.index("Successfully installed hello-1.0")


def test_pip_takes_pre(term):
    """`pip install --pre` is what OpenVoiceOS' instructions say."""
    asked = []
    term.host.pip = lambda sub, packages: asked.append(packages) or {"ok": True, "output": ""}
    term.run('pip install --pre "phoonnx[espeak]"')
    assert asked == [["phoonnx[espeak]"]]
    term.host.pip = lambda sub, packages, pre=False: asked.append(pre) or {"ok": True, "output": ""}
    term.run("pip install --pre phoonnx")
    term.run("pip install phoonnx")
    assert asked[1:] == [True, False]


def test_pip_from_an_older_host_shows_its_output(term):
    term.host.pip = lambda sub, packages: {"ok": True, "output": "Requirement already satisfied: hello==1.0"}
    assert "Requirement already satisfied: hello==1.0" in term.run("pip install hello")


@pytest.fixture
def clone(term, monkeypatch):
    fake_github(monkeypatch, {"a.py": b"x = 1\n", "locale/en-us/hi.dialog": b"hi\n"})
    term.opened, term.clip = [], []
    term.host.open_url = lambda url: term.opened.append(url) or True
    term.host.clipboard_write = lambda text: term.clip.append(text) or True
    term.run("git clone github.com/me/hello")
    term.run("cd hello")
    return term


def test_propose_opens_githubs_editor_with_the_file_on_the_clipboard(clone):
    assert "nothing to propose" in clone.run("propose")
    (clone.tmp / "hello/locale/en-us/hi.dialog").write_text("hi there\n")
    out = clone.run("propose")
    assert clone.opened == ["https://github.com/me/hello/edit/main/locale/en-us/hi.dialog"]
    assert clone.clip == ["hi there\n"] and "Propose changes" in out
    assert "propose" in clone.run("git push")


def test_propose_one_file_at_a_time(clone):
    (clone.tmp / "hello/a.py").write_text("x = 2\n")
    (clone.tmp / "hello/new file.txt").write_text("n & m\n")
    out = clone.run("propose")
    assert "a.py" in out and "new file.txt" in out and not clone.opened
    clone.run("cd locale")
    clone.run("propose ../a.py")
    assert clone.opened[-1].endswith("/edit/main/a.py")
    clone.run("propose 'new file.txt' --to you:patch-1")
    assert clone.opened[-1] == "https://github.com/you/hello/new/patch-1?filename=new+file.txt&value=n+%26+m%0A"
    assert clone.clip == ["x = 2\n"]            # a new file comes along in the address
    (clone.tmp / "hello/a.py").unlink()
    clone.run("propose a.py")
    assert clone.opened[-1].endswith("/delete/main/a.py")


def test_propose_doesnt_undo_what_others_did(clone):
    (clone.tmp / "hello/a.py").write_text("x = 2\n")
    fake_github.files["a.py"] = b"x = 3\n"
    assert "git pull" in clone.run("propose") and not clone.opened
