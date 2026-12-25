"""The bus (#4), commands from plugins (#6) and the everyday commands (#9)."""
import json

from test_ovos_system import term  # noqa: F401 – the fixture

import pytest

from emkay_terminal.commands import REGISTRY, load_plugins


@pytest.fixture
def t(term):
    """term, with run() giving only the command's own output (not the next prompt)."""
    run = term.run
    term.run = lambda line: run(line).rsplit("\remkay@", 1)[0]
    return term


def put(term, name, text):
    with open(term.fs.home + "/" + name, "w") as f:
        f.write(text)


def test_bus_watch_shows_heard_intent_and_said(term):
    term.run("bus watch")
    assert term.fg is not None
    term.screen_log.clear()
    term.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["what time is it"]})
    out = "".join(term.screen_log)
    assert "heard" in out and "what time is it" in out
    assert "intent" in out and "TimeSkill.handle" in out
    assert "said" in out and "ten past five" in out
    assert "ovos.utterance.handled" not in out
    term.feed("\x03")
    assert term.fg is None and not term.host.fake_bus.fns


def test_bus_listen_filters_and_emit_sends(term):
    term.run("bus listen -d speak")
    term.screen_log.clear()
    term.host.fake_bus.deliver({"type": "gui.value.set", "data": {}, "context": {}})
    term.host.fake_bus.deliver({"type": "speak", "data": {"utterance": "hi"}, "context": {}})
    out = "".join(term.screen_log)
    assert "gui.value.set" not in out and '{"utterance": "hi"}' in out
    term.feed("\x03")
    assert "sent my.test" in term.run("bus emit my.test '{\"a\": 1}'")
    assert term.host.fake_bus.sent[-1] == ("my.test", {"a": 1})
    assert "isn't JSON" in term.run("bus emit my.test {nope")


def test_text_tools(t):
    term = t
    put(term, "t.txt", "b 2\na 1\nb 2\nc 10\n")
    assert term.run("sort t.txt").split() == ["a", "1", "b", "2", "b", "2", "c", "10"]
    assert term.run("sort -u t.txt | uniq -c").split() == ["1", "a", "1", "1", "b", "2", "1", "c", "10"]
    assert term.run("cut -d ' ' -f 2 t.txt").split() == ["2", "1", "2", "10"]
    assert term.run("echo hello | tr a-z A-Z").strip() == "HELLO"
    assert term.run("echo hello | tr -d l").strip() == "heo"
    assert term.run("echo 'hello world' | sed 's/o/0/g'").strip() == "hell0 w0rld"
    assert term.run("echo 'hello world' | sed 's|\\(\\w*\\) \\(\\w*\\)|\\2 \\1|'").strip() == "world hello"
    term.run("sed -i 's/b/B/' t.txt")
    assert term.run("cat t.txt").split()[0] == "B"
    assert term.run("echo abc | rev").strip() == "cba"
    assert "     1\tB 2" in term.run("nl t.txt")
    term.run("echo x | tee one.txt")
    assert term.run("cat one.txt").strip() == "x"
    put(term, "cols.txt", "a bb c\naaa b cc\n")
    assert term.run("column -t cols.txt").splitlines()[0] == "a    bb  c"


def test_jq(t):
    term = t
    doc = {"lang": "da-dk", "skills": [{"id": "a", "on": True}, {"id": "b", "on": False}], "n": 3}
    put(term, "c.json", json.dumps(doc))
    assert term.run("jq -r .lang c.json").strip() == "da-dk"
    assert term.run("jq -r '.skills[].id' c.json").split() == ["a", "b"]
    assert term.run("jq -r '.skills[] | select(.on == true) | .id' c.json").strip() == "a"
    assert term.run("jq 'keys' -c c.json").strip() == '["lang", "n", "skills"]'
    assert term.run("jq '.skills | length' c.json").strip() == "2"
    put(term, "lines.json", '{"a": 1}\n{"a": 2}\n')
    assert term.run("jq .a lines.json").split() == ["1", "2"]


def test_looking_around(t):
    term = t
    term.run("mkdir -p d/e && touch d/e/f.py d/g.json")
    out = term.run("tree d")
    assert "├── e" in out and "f.py" in out and "2 folders" not in out and "1 folders, 2 files" in out
    assert "Python" in term.run("file d/e/f.py")
    assert "Size" in term.run("stat d/g.json")
    assert "terminal command" in term.run("which ls")
    assert term.run("date +%Y").strip().isdigit()
    assert "Mo Tu We" in term.run("cal 12 2026")
    import platform
    assert term.run("hostname").strip() == platform.node()       # as uname -n on a real machine
    term.run("export GREETING=hi")
    assert term.run("echo $GREETING").strip() == "hi"
    term.run("unset GREETING")
    assert "GREETING" not in term.run("env")
    term.run("alias ll='ls -l'")
    assert "alias for" in term.run("type ll")
    assert "g.json" in term.run("ll d")
    term.run("unalias ll")
    assert "not found" in term.run("ll")


def test_time_and_watch(t):
    term = t
    out = term.run("time echo hi")
    assert "hi" in out and "real" in out
    term.run("sleep 1")
    assert term.fg is not None
    term.host.timers[-1]()
    assert term.fg is None
    term.run("watch -n 1 echo tick")
    assert "tick" in "".join(term.screen_log) and term.fg is not None
    term.feed("\x03")
    assert term.fg is None and not term.host.timers


def test_fun(t):
    term = t
    assert "◉" in term.run("cowsay moo") and "< moo >" in term.run("cowsay moo")
    assert term.run("fortune").strip()
    term.run("sl")
    assert term.fg is not None
    term.feed("q")
    assert term.fg is None


def test_a_plugin_command(term, monkeypatch):
    class EP:
        name = "hello-plugin"

        def load(self):
            def hello(ctx, args):
                """say hello from a plugin"""
                ctx.out("hello from a plugin\n")
                return 0
            return hello

    from importlib import metadata

    import emkay_terminal.commands as c
    monkeypatch.setattr(metadata, "entry_points", lambda group=None: [EP()] if group == c.GROUP else [])
    monkeypatch.setattr(c, "_loaded", False)
    load_plugins()
    try:
        assert "hello from a plugin" in term.run("hello-plugin")
        assert "say hello from a plugin" in term.run("help")
    finally:
        REGISTRY.pop("hello-plugin", None)


def test_a_command_is_there_after_pip_install_and_gone_after_uninstall(term, monkeypatch):
    """terminal#75: the packages were only looked through once, when the terminal started."""
    class EP:
        name = "just-came"

        def load(self):
            def just_came(ctx, args):
                """it came with pip"""
                ctx.out("here already\n")
                return 0
            return just_came

    from importlib import metadata

    import emkay_terminal.commands as c
    installed = []
    monkeypatch.setattr(metadata, "entry_points", lambda group=None: list(installed) if group == c.GROUP else [])

    def pip(sub, packages, say=None):
        installed[:] = [EP()] if sub == "install" else []
        return {"ok": True}
    monkeypatch.setattr(term.host, "pip", pip, raising=False)
    assert "here already" not in term.run("just-came")
    term.run("pip install just-came")
    assert "here already" in term.run("just-came")
    term.run("pip install just-came")                    # again: still one, still there
    assert "here already" in term.run("just-came")
    term.run("pip uninstall just-came")
    assert "here already" not in term.run("just-came")


def test_help_with_dash_dash_help_and_dash_h(t):
    out = t.run("sort --help")
    assert "sort" in out and "Usage: sort" in out
    assert "Usage: jq" in t.run("jq -h")
    assert "Usage: df" not in t.run("df -h")            # -h is df's own: sizes for people
    assert "Usage: df" in t.run("df --help")
    assert "sort --help" in t.run("sort --nope")         # a wrong option points to the help


def test_scripts_sh_and_source(t):
    term = t
    put(term, "hello.sh", "#!/usr/bin/env emkay-terminal\n# a comment\nexport WHO=$1\necho hello $WHO > out.txt\n"
                          "echo args $# $@\nfalse_cmd && echo never\necho after\ncd /opt\n")
    out = term.run("sh hello.sh Emkay world")
    assert "args 2 Emkay world" in out and "never" not in out and "after" in out
    assert term.run("cat out.txt").strip() == "hello Emkay"
    assert "WHO" not in term.env and term.fs.cwd == term.fs.home          # sh: nothing stays
    term.run("source hello.sh Emkay")
    assert term.env.get("WHO") == "Emkay" and term.fs.cwd != term.fs.home  # source: it stays
    assert "1" not in term.env


def test_a_script_inside_watch_and_time(t):
    put(t, "two.sh", "echo one\necho two\n")
    out = t.run("time sh two.sh")
    assert "one" in out and "two" in out and "real" in out


def test_emkayrc_runs_at_start(t):
    put(t, ".emkayrc", "alias hi='echo hi there'\nexport FROM_RC=yes\n")
    t.screen_log.clear()
    t.start()
    assert "Ran ~/.emkayrc" in "".join(t.screen_log)
    assert t.env.get("FROM_RC") == "yes" and t.run("hi").strip() == "hi there"


def test_clip_sends_osc52_when_the_host_cant(t):
    import base64
    put(t, "log.txt", "one\ntwo\n")
    t.screen_log.clear()
    out = t.run("cat log.txt | clip")
    raw = "".join(t.screen_log)
    assert "\x1b]52;c;" + base64.b64encode(b"one\ntwo\n").decode() + "\x07" in raw
    assert "Copied 2 lines (8 characters)" in out
    assert "nothing to copy" in t.run("echo -n | clip")


def test_clip_and_paste_through_the_host(t):
    box = {}
    t.host.clipboard_write = lambda text: box.update(text=text) or True
    t.host.clipboard_read = lambda: box.get("text")
    t.screen_log.clear()
    t.run("echo hello | clip")
    assert box["text"] == "hello\n" and "\x1b]52" not in "".join(t.screen_log)
    assert t.run("paste | tr a-z A-Z").strip() == "HELLO"
    t.host.clipboard_read = lambda: None
    assert "can't be read" in t.run("paste")
