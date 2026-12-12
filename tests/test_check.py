"""Checking JSON/YAML in nano and ovos-config check (#38), and nano's YAML view (#39)."""
import json

from test_ovos_system import term  # noqa: F401 – the fixture

from emkay_terminal import check


def test_problems_in_plain_words():
    p = check.problem("json", '{\n  "a": 1\n  "b": 2\n}')
    assert (p.line, p.what) == (3, "comma")
    p = check.problem("json", '{"a": 1,\n}')
    assert (p.line, p.what) == (1, "trailing_comma")
    assert check.problem("json", '// a comment\n{"a": 1}') is None
    assert check.problem("yaml", "a: [1, 2\n").what == "yaml"
    assert check.problem("json", '{"a": "on"}') is None


def test_mycroft_conf_is_json():
    assert check.kind_of("/x/mycroft.conf", '{"lang": "da-dk"}') == "json"
    assert check.kind_of("/x/mycroft.conf", "// hi\n{}") == "json"
    assert check.kind_of("/x/other.conf", "KEY=value") is None


def test_yaml_keeps_on_and_no_as_text():
    data = check.load("yaml", "a: on\nb: no\nc: true\n")
    assert data == {"a": "on", "b": "no", "c": True}
    assert check.load("yaml", check.dump("yaml", {"a": "on"})) == {"a": "on"}


def _nano(term, path, text):
    with open(term.fs.real(term.fs.abs(path)) if hasattr(term.fs, "real") else path, "w") as f:
        f.write(text)
    term.run(f"nano {path}")
    return term.fg


def keys(term, *ks):
    for k in ks:
        term.fg.key(k)


def test_nano_asks_before_saving_broken_json(term):
    term.start()
    ed = _nano(term, "a.json", '{"a": 1}\n')
    ed.y, ed.x = 0, 7
    keys(term, ",", "ctrl-s")
    assert ed.prompt and "comma too many" in ed.prompt[0]
    keys(term, "n")
    assert ed.modified
    keys(term, "ctrl-s", "y")
    assert not ed.modified
    assert open(term.fs.real(term.fs.abs("a.json"))).read() == '{"a": 1,}\n'


def test_nano_shows_json_as_yaml_and_saves_json(term):
    term.start()
    ed = _nano(term, "mycroft.conf", '{\n  "lang": "da-dk",\n  "x": {"on": "on"}\n}\n')
    keys(term, "alt-y")
    assert ed.view == "yaml" and ed.lines[0] == "lang: da-dk"
    ed.lines[0] = "lang: en-us"
    ed.modified = True
    keys(term, "ctrl-s")
    saved = open(term.fs.real(term.fs.abs("mycroft.conf"))).read()
    assert json.loads(saved) == {"lang": "en-us", "x": {"on": "on"}}
    assert saved.startswith('{\n  "lang"')
    keys(term, "alt-j")
    assert ed.view == "json" and ed.lines[0] == "{"


def test_broken_yaml_view_isnt_saved(term):
    term.start()
    ed = _nano(term, "b.json", '{"a": 1}\n')
    keys(term, "alt-y")
    ed.lines[0] = "a: [1"
    ed.modified = True
    keys(term, "ctrl-s")
    assert ed.modified and "fix it first" in ed.message
    assert open(term.fs.real(term.fs.abs("b.json"))).read() == '{"a": 1}\n'


def test_ovos_config_check(term):
    term.start()
    with open(term.fs.real(term.fs.abs("good.json")), "w") as f:
        f.write('{"a": 1}')
    with open(term.fs.real(term.fs.abs("bad.conf")), "w") as f:
        f.write('{"a": 1\n "b": 2}')
    out = term.run("ovos-config check good.json bad.conf")
    assert "good.json" in out and "line 2, column 2: a comma is missing" in out
    assert "1" in term.run("echo $?")


def test_alt_keys():
    from emkay_terminal.session import keys as parse
    assert list(parse("\x1by")) == ["alt-y"]
    assert list(parse("\x1b[A")) == ["up"]
