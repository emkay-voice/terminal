"""Shell scripts (terminal#52): if, for, while/until, case, functions, $( … ), $(( … )), ||."""
import re

import pytest

from emkay_terminal import Session, shell
from emkay_terminal.host import Host

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class H(Host):
    name = "test"

    def skill_dirs(self):
        return {}


@pytest.fixture
def term(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    screen = []
    s = Session(screen.append, host=H("en"), lang="en", history_file=str(tmp_path / "hist"))
    s.fs.home = s.fs.cwd = str(tmp_path)
    s.env["HOME"] = str(tmp_path)
    s.tmp, s.screen_log = tmp_path, screen

    def run(line):
        screen.clear()
        s.feed(line + "\r")
        out = ANSI.sub("", "".join(screen)).replace("\r\n", "\n")
        out = out.split("\n", 1)[1] if "\n" in out else out
        return out.rsplit("\remkay@", 1)[0]
    s.run = run
    return s


def lines(out):
    return [l for l in out.splitlines() if l.strip() and not l.startswith("\r")]


def test_if_elif_else(term):
    assert lines(term.run("if [ 3 -gt 2 ]; then echo big; else echo small; fi")) == ["big"]
    assert lines(term.run("n=5; if [ $n -lt 3 ]; then echo a; elif [ $n -lt 9 ]; then echo b; else echo c; fi")) == ["b"]
    assert lines(term.run("if false; then echo no; fi; echo after")) == ["after"]


def test_for_with_substitution_and_globs(term):
    assert lines(term.run("for i in $(seq 1 3); do echo n$i; done")) == ["n1", "n2", "n3"]
    (term.tmp / "a.txt").write_text("")
    (term.tmp / "b.txt").write_text("")
    assert lines(term.run("for f in *.txt; do echo got $f; done")) == ["got a.txt", "got b.txt"]


def test_while_until_and_arithmetic(term):
    assert lines(term.run("i=0; while [ $i -lt 3 ]; do echo w$i; i=$((i + 1)); done")) == ["w0", "w1", "w2"]
    assert lines(term.run("i=0; until [ $i -ge 2 ]; do echo u$i; i=$((i+1)); done")) == ["u0", "u1"]
    assert lines(term.run("echo $(( (2 + 3) * 4 % 7 ))")) == ["6"]


def test_case(term):
    script = "x=hello; case $x in h*) echo starts;; *) echo other;; esac"
    assert lines(term.run(script)) == ["starts"]
    assert lines(term.run("case bye in h*|x) echo starts;; *) echo other;; esac")) == ["other"]


def test_functions_arguments_and_return(term):
    term.run('greet() { echo "hi $1 ($#)"; return 3; }')
    assert lines(term.run("greet you there")) == ["hi you (2)"]
    assert lines(term.run("echo $?")) == ["3"]


def test_break_and_continue(term):
    assert lines(term.run("for i in 1 2 3 4; do [ $i = 3 ] && break; echo $i; done")) == ["1", "2"]
    assert lines(term.run("for i in 1 2 3; do [ $i = 2 ] && continue; echo $i; done")) == ["1", "3"]


def test_and_or(term):
    assert lines(term.run("false || echo yes")) == ["yes"]
    assert lines(term.run("true || echo no; echo end")) == ["end"]
    assert lines(term.run("false && echo no || echo c")) == ["c"]


def test_a_loop_typed_over_more_lines(term):
    term.run("for i in 1 2; do")
    assert ANSI.sub("", term.prompt_text()).strip() == ">"
    term.run("echo line $i")
    out = term.run("done")
    assert lines(out) == ["line 1", "line 2"]
    assert "emkay@" in term.prompt_text()


def test_a_script_file_with_its_arguments_and_exit(term):
    (term.tmp / "s.sh").write_text("#!/bin/sh\n# a script\nfor a in \"$@\"; do\n  echo arg $a\ndone\nexit 4\necho never\n")
    assert "chmod +x first" in term.run("./s.sh one")
    term.run("chmod +x s.sh")
    assert lines(term.run("./s.sh one two")) == ["arg one", "arg two"]
    assert lines(term.run("echo $?")) == ["4"]
    assert not term.closed                       # exit ends the script, not the terminal


def test_sh_c_and_source(term):
    assert lines(term.run("sh -c 'for x in a b; do echo $x; done'")) == ["a", "b"]


def test_small_commands(term):
    assert lines(term.run("printf '%s=%d\\n' n 7")) == ["n=7"]
    assert lines(term.run("basename /a/b/c.py .py; dirname /a/b/c.py")) == ["c", "/a/b"]
    assert lines(term.run("expr 6 \\* 7")) == ["42"]
    term.run("echo hello world | read a b")
    assert lines(term.run("echo $a-$b")) == ["hello-world"]
    assert lines(term.run("test -z '' && echo empty")) == ["empty"]


def test_an_endless_loop_is_stopped(term, monkeypatch):
    monkeypatch.setattr(shell, "MAX_TURNS", 5)
    assert "looked endless" in term.run("while true; do true; done")


def test_split_and_read():
    assert shell.split("a; b\nc ;; d # note\n") == ["a", "b", "c", ";;", "d"]
    assert shell.split('echo "a; b"') == ['echo "a; b"']
    with pytest.raises(shell.Incomplete):
        shell.read("if true; then")
    nodes = shell.read("f() { echo x; }")
    assert isinstance(nodes[0], shell.Func) and nodes[0].name == "f"


def test_a_script_over_many_lines(term):
    (term.tmp / "demo.sh").write_text(
        "n=0\nfor f in $(seq 3); do\n  if [ $f -eq 2 ]; then\n    echo two\n  else\n    echo x$f\n  fi\n"
        "  n=$((n + f))\ndone\necho total $n\ncase $n in\n  6) echo six ;;\n  *) echo other ;;\nesac\n")
    assert lines(term.run("sh demo.sh")) == ["x1", "two", "x3", "total 6", "six"]
    term.run("case 6 in")
    term.run("6) echo six ;;")
    assert lines(term.run("esac")) == ["six"]


def test_functions_inside_substitution(term):
    term.run("add() { echo $(( $1 + $2 )); }")
    assert lines(term.run('echo "[$(add 20 22)] [$#]"')) == ["[42] [0]"]
    assert lines(term.run("for i in 1 2; do echo $(add $i 10); done")) == ["11", "12"]


def test_the_selftest_script(term):
    from pathlib import Path
    (term.tmp / "selftest.sh").write_text((Path(__file__).parent.parent / "examples" / "selftest.sh").read_text())
    out = term.run("sh selftest.sh")
    assert "0 failed" in out and "✗" not in out, out
