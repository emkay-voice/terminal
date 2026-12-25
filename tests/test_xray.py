"""xray (#36): what happened with a question."""
import json

import pytest

from test_ovos_system import term  # noqa: F401 – the fixture

from emkay_terminal.commands import xray as X


@pytest.fixture
def t(term, monkeypatch):
    monkeypatch.setattr(X, "QUIET", 0)
    run = term.run
    term.run = lambda line: run(line).rsplit("\remkay@", 1)[0]
    term.start()
    return term


def tick(t):
    for fn in list(t.host.timers):
        fn()


def test_ask_and_see(t):
    t.screen_log.clear()
    t.run('xray "what time is it"')
    tick(t)
    out = "".join(t.screen_log)
    assert "what time is it" in out and "my-skill.test" in out and "ten past five" in out
    assert t.fg is None


def test_the_last_question_and_json(t):
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["what time is it"]})
    out = t.run("xray")
    assert "what time is it" in out and "It's ten past five." in out
    d = json.loads(t.run("xray --json").strip())
    assert d["text"] == "what time is it" and d["taker"].startswith("my-skill.test")


def test_nobody_understood(t):
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["blorp"]})
    assert "nobody" in t.run("xray").lower()


def test_why_my_skill_didnt(t):
    t.screen_log.clear()
    t.run('xray why "blorp" my-skill.test')
    tick(t)
    out = "".join(t.screen_log)
    assert "Nobody took it" in out
    t.screen_log.clear()
    t.run('why "what time is it" my-skill.test')
    tick(t)
    assert "my-skill.test took it" in "".join(t.screen_log)


def test_a_list_through_a_pipe(t):
    with open(t.fs.home + "/s.txt", "w") as f:
        f.write("what time is it\nblorp\n")
    t.screen_log.clear()
    t.run("cat s.txt | xray")
    tick(t)
    tick(t)
    out = "".join(t.screen_log)
    assert "what time is it\tmy-skill.test" in out and "blorp\t—\tunhandled" in out


def test_man_xray_explains_the_pipeline(t):
    assert "fallbacks" in t.run("man xray")


def test_debug_with_xray(t):
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["what time is it"]})
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["blorp"]})
    out = t.run("emkay debug --xray")
    assert "xray" in out and "my-skill.test" in out and "unhandled" in out
    assert "what time is it" not in out and "blorp" not in out and "“[…]”" in out
    out = t.run("emkay debug --xray -n 1 --all")
    assert "blorp" in out and "what time is it" not in out


def test_debug_trace_file(t):
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["what time is it"]})
    t.run("emkay debug --trace trace.json")
    d = json.loads(open(t.fs.home + "/trace.json").read())
    assert d[0]["text"] == "[…]" and d[0]["messages"] and "ten past five" not in json.dumps(d)
    t.run("emkay debug --all --trace trace.json")
    assert "what time is it" in open(t.fs.home + "/trace.json").read()


def test_replay_makes_a_script_that_asks_again(t):
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ['say "hi" for $5']})
    t.host.fake_bus.send("recognizer_loop:utterance", {"utterances": ["what time is it"]})
    t.run("emkay replay > repro.sh")
    text = open(t.fs.home + "/repro.sh").read()
    assert text.startswith("#!/bin/sh") and 'xray "what time is it"' in text and '\\"hi\\"' in text
    t.screen_log.clear()
    t.run("sh repro.sh")
    for _ in range(4):
        tick(t)
    out = "".join(t.screen_log)
    assert 'say "hi" for $5' in out and "ten past five" in out


def test_profile_scripts_named_in_the_welcome(term):
    import os
    d = term.fs.home + "/scripts"
    os.makedirs(d, exist_ok=True)
    open(d + "/routing.sh", "w").write('xray "what time is it"\n')
    open(d + "/.profile.json", "w").write('{"name": "Review", "trusted": false, "source": "example.org"}')
    term.screen_log.clear()
    term.start()
    out = "".join(term.screen_log)
    assert "Review" in out and "sh ~/scripts/routing.sh" in out and "example.org" in out
    assert "ten past five" not in out          # named, never run by itself


def test_the_one_that_was_chosen_took_it_not_the_first_that_offered(monkeypatch):
    """Common query asks everybody: an offer isn't an answer yet."""
    import sys
    monkeypatch.setitem(sys.modules, "ovos_routing_judge", None)

    class Turn:
        end = 1.0
        steps = [(0.1, "query", "tower.test: 330 metres"), (0.1, "query", "boaster.test: about as tall as a cow"),
                 (6.3, "intent", "boaster.test → action.boaster.test")]
    assert X._verdict(Turn)["taker"] == "boaster.test"
