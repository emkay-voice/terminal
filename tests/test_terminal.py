import json
import os
import re
import sys
from pathlib import Path

import pytest

from emkay_terminal import Session
from emkay_terminal.host import Host
from emkay_terminal.overlay import Overlay
from emkay_terminal.parse import ParseError, parse
from emkay_terminal.session import keys

#: a file for each Emkay language (emkay-voice/design languages.json)
LANGS = ["ca", "da", "de", "en", "es", "eu", "fr", "gl", "it", "nb", "nl", "pt", "pt-BR", "sv"]
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class FakeHost(Host):
    name = "test"

    def __init__(self, skills=None):
        super().__init__("en")
        self._skills = skills or {}
        self.timers = []

    def skill_dirs(self):
        return dict(self._skills)

    def version(self):
        return "Emkay test"

    def every(self, seconds, fn):
        self.timers.append(fn)
        return lambda: self.timers.remove(fn)


@pytest.fixture
def term(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    skill = tmp_path / "site" / "my_skill"
    (skill / "locale" / "en-us").mkdir(parents=True)
    (skill / "locale" / "en-us" / "hello.dialog").write_text("Hello there\nHi\n")
    (skill / "__init__.py").write_text("")
    screen = []
    host = FakeHost({"my-skill.test": str(skill)})
    s = Session(screen.append, host=host, lang="en", overlay=Overlay(str(tmp_path / "ov")),
                history_file=str(tmp_path / "hist"))
    s.fs.home = s.fs.cwd = str(tmp_path)
    s.env["HOME"] = str(tmp_path)

    def run(line):
        screen.clear()
        s.feed(line + "\r")
        out = ANSI.sub("", "".join(screen)).replace("\r\n", "\n")
        out = out.split("\n", 1)[1] if "\n" in out else out   # not the typed line itself
        return out.rsplit("\remkay@", 1)[0] if s.fg is None else out   # nor the next prompt
    s.run = run
    s.screen_log = screen
    s.tmp = tmp_path
    return s


def test_keys():
    assert list(keys("ab\x1b[A\r\x7f\x03")) == ["a", "b", "up", "enter", "backspace", "ctrl-c"]
    assert list(keys("\x1b[3~\x1b[1;5D")) == ["delete", "word-left"]


def test_parse():
    p = parse("ls -l | grep x > out.txt; echo 'a b' && cat \"$HOME\"", {"HOME": "/h"})
    assert len(p) == 3
    assert [[w.text for w in s] for s in p[0].stages] == [["ls", "-l"], ["grep", "x"]]
    assert p[0].out.text == "out.txt"
    assert p[1].then == "&&"
    assert p[2].stages[0][1].text == "/h"
    assert parse("ls *.py", {})[0].stages[0][1].glob
    assert not parse("ls '*.py'", {})[0].stages[0][1].glob
    with pytest.raises(ParseError):
        parse("echo 'open", {})


def test_welcome_has_the_face(term):
    term.start()
    out = "".join(term.screen_log)
    assert "◉   ◉" in out and "E M K A Y   T E R M I N A L" in out
    assert "emkay@test" in out


def test_files(term):
    term.run("mkdir -p a/b && echo hello > a/b/f.txt")
    assert (term.tmp / "a" / "b" / "f.txt").read_text() == "hello\n"
    assert "hello" in term.run("cat a/b/f.txt")
    term.run("echo more >> a/b/f.txt")
    assert term.run("wc -l a/b/f.txt").split()[0] == "2"
    assert term.run("cat a/b/f.txt | grep -c more").strip() == "1"
    term.run("cp -r a c && mv c/b/f.txt c/g.txt")
    assert (term.tmp / "c" / "g.txt").exists()
    assert "g.txt" in term.run("ls -1 c")
    term.run("rm -r c")
    assert not (term.tmp / "c").exists()
    assert "no such file" in term.run("cat nope")


def test_cd_and_prompt(term):
    term.run("mkdir x")
    term.run("cd x")
    assert term.fs.show(term.fs.cwd) == "~/x"
    assert "emkay@test:~/x$" in term.prompt_text().replace("\x1b[38;5;39m", "").replace("\x1b[0m", "").replace("\x1b[38;5;78m", "")
    term.run("cd -")
    assert term.fs.cwd == str(term.tmp)


def test_skills_folder(term):
    assert "my-skill.test" in term.run("ls /opt/emkay/skills")
    assert "Hello there" in term.run("cat /opt/emkay/skills/my-skill.test/locale/en-us/hello.dialog")
    out = term.run("grep -rn Hi /opt/emkay/skills/my-skill.test")
    assert "hello.dialog:2:Hi" in out
    assert "/opt/emkay/skills/my-skill.test/locale/en-us/hello.dialog" in term.run("find /opt/emkay/skills -name '*.dialog'")


def test_head_tail_follow(term):
    (term.tmp / "log.txt").write_text("".join(f"{i}\n" for i in range(30)))
    assert term.run("head -3 log.txt").startswith("0\n1\n2\n")
    assert term.run("tail -n 2 log.txt").startswith("28\n29\n")
    out = term.run("tail -f log.txt | grep 3")
    assert "23" in out
    with open(term.tmp / "log.txt", "a") as f:
        f.write("33\n44\n")
    term.screen_log.clear()
    term.host.timers[0]()
    assert "33" in ANSI.sub("", "".join(term.screen_log)) and "44" not in "".join(term.screen_log)
    term.feed("\x03")
    assert not term.host.timers and term.fg is None


def test_unknown_command(term):
    assert "nosuch: command not found" in term.run("nosuch")
    assert term.env["?"] == "127"


def test_help(term):
    out = term.run("help")
    assert "Files" in out and "ls" in out and "emkay" in out
    page = term.run("help ls")
    assert "SYNOPSIS" in page and "EXAMPLES" in page and "ls -la" in page
    assert "Usage: ls" in term.run("ls --help")


def test_history_and_completion(term):
    term.run("echo one")
    term.screen_log.clear()
    term.feed("\x1b[A")
    assert term.line == "echo one"
    term.feed("\x03")
    term.feed("ec\t")
    assert term.line == "echo "
    term.feed("\x03")
    (term.tmp / "longname.txt").write_text("x")
    term.feed("cat lon\t")
    assert term.line == "cat longname.txt "


def test_less(term):
    (term.tmp / "big.txt").write_text("".join(f"line {i}\n" for i in range(100)))
    term.run("less big.txt")
    assert term.fg is not None
    term.feed(" ")
    assert term.fg.top == 23
    term.feed("q")
    assert term.fg is None


def _fake_dist(tmp_path, monkeypatch):
    """An installed package 'demo-skill' 1.0 in a site folder of its own."""
    site = tmp_path / "site2"
    pkg = site / "demo_skill"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("x = 1\n")
    (pkg / "a.dialog").write_text("original\n")
    info = site / "demo_skill-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: demo-skill\nVersion: 1.0\n")
    (info / "RECORD").write_text("demo_skill/__init__.py,,\ndemo_skill/a.dialog,,\ndemo_skill-1.0.dist-info/METADATA,,\n")
    monkeypatch.syspath_prepend(str(site))
    return site, pkg, info


def test_overlay(term, tmp_path, monkeypatch):
    site, pkg, info = _fake_dist(tmp_path, monkeypatch)
    term.overlay.forget()
    term.run(f"echo changed > {pkg}/a.dialog")
    assert (pkg / "a.dialog").read_text() == "changed\n"
    out = term.run("emkay diff demo-skill")
    assert "-original" in out and "+changed" in out
    # a reload: the package comes back as it shipped, and the overlay is laid on
    (pkg / "a.dialog").write_text("original\n")
    ov = Overlay(str(tmp_path / "ov"))
    assert ov.apply()["applied"] == 1
    assert (pkg / "a.dialog").read_text() == "changed\n"
    # removing a package's file is refused
    assert "belongs to demo-skill" in term.run(f"rm {pkg}/a.dialog")
    assert "1 change" in term.run("emkay reset demo-skill")
    assert (pkg / "a.dialog").read_text() == "original\n"
    assert "No changes" in term.run("emkay diff")


def test_overlay_new_version_is_left_alone(tmp_path, monkeypatch):
    site, pkg, info = _fake_dist(tmp_path, monkeypatch)
    ov = Overlay(str(tmp_path / "ov"))
    f = str(pkg / "a.dialog")
    ov.before_write(f)
    Path(f).write_text("mine\n")
    ov.after_write(f)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: demo-skill\nVersion: 2.0\n")
    Path(f).write_text("new upstream\n")
    res = ov.apply()
    assert res["applied"] == 0 and len(res["stale"]) == 1
    assert Path(f).read_text() == "new upstream\n"
    assert "+mine" in ov.diff()
    ov.reset()
    assert Path(f).read_text() == "new upstream\n"


def test_status_and_export(term):
    out = term.run("emkay status")
    assert "Emkay test" in out and "Your changes" in out
    assert "Saved: ~/export/" in term.run("emkay export my-skill.test")


def test_every_language_has_every_key():
    folder = Path(__file__).parent.parent / "emkay_terminal" / "locale"
    en = json.loads((folder / "en.json").read_text())
    for code in LANGS:
        data = json.loads((folder / f"{code}.json").read_text())
        missing = set(en) - set(data)
        assert not missing, (code, sorted(missing))
        for k, v in data.items():
            assert set(re.findall(r"\{(\w+)\}", v)) == set(re.findall(r"\{(\w+)\}", en[k])), (code, k)


def test_every_command_has_words():
    from emkay_terminal.commands import REGISTRY
    folder = Path(__file__).parent.parent / "emkay_terminal" / "locale"
    en = json.loads((folder / "en.json").read_text())
    for cmd in REGISTRY.values():
        assert "cmd." + cmd.name in en, cmd.name
        assert "group." + cmd.group in en, cmd.group


def test_every_command_has_a_page():
    """man <command> says what it does in plain words and shows an example, for every built-in one."""
    import json
    from emkay_terminal.commands import REGISTRY, load_builtin
    from emkay_terminal.commands.helpdata import EXAMPLES
    load_builtin()
    en = json.load(open(Path(__file__).parent.parent / "emkay_terminal/locale/en.json", encoding="utf-8"))
    names = {c.name for c in REGISTRY.values() if c.group != "plugins"}
    assert sorted(n for n in names if "about." + n not in en) == []
    assert sorted(n for n in names if n not in EXAMPLES) == []


def test_export_into_an_editors_workspace(term):
    import io
    import zipfile
    got = {}
    term.host.export = lambda name, data: got.update(name=name, data=data) or True
    out = term.run("emkay export my-skill.test")
    assert "in your workspace too" in out
    names = zipfile.ZipFile(io.BytesIO(got["data"])).namelist()
    assert got["name"] == "my-skill.test" and "my-skill.test/locale/en-us/hello.dialog" in names


def test_nano_opens_in_an_editor_when_there_is_one(term):
    opened = []
    term.host.edit = lambda path: opened.append(path) or True
    term.run("nano notes.txt")
    assert opened and opened[0].endswith("/notes.txt") and term.fg is None


def test_fortunes_in_every_language():
    from emkay_terminal.commands.fun import _fortunes
    folder = Path(__file__).parent.parent / "emkay_terminal" / "locale"
    for code in LANGS:
        lines = json.loads((folder / "fortunes" / f"{code}.json").read_text())
        assert len(lines) == 15, code
    assert "Der er intet sted som ~" in _fortunes("da-DK")
    assert "Não há lugar como ~" in _fortunes("pt-br") and _fortunes("xx") == _fortunes("en")


def test_find_and_grep_go_into_the_home_folders_that_are_links(term):
    """Emkay from a profile: ~/.local and ~/.config are links, and were passed over in silence (terminal#76)."""
    kept = term.tmp / "kept"
    (kept / "state").mkdir(parents=True)
    (kept / "state" / "said.txt").write_text("the bicycle key is in the blue jar\n")
    (term.tmp / "home").mkdir()
    term.fs.home = term.fs.cwd = str(term.tmp / "home")
    (term.tmp / "home" / ".local").symlink_to(kept)
    (term.tmp / "home" / "elsewhere").symlink_to(kept)          # any other link stays a link, as in Linux
    assert term.run("find . -type f").split() == ["./.local/state/said.txt"]
    assert term.run("grep -rl bicycle .").strip() == ".local/state/said.txt"
    assert term.run("grep -rE 'bicycle|car' .").count("blue jar") == 1
