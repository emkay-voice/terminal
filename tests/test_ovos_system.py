"""OVOS' own tools (#3) and seeing what's going on (#8), with a bus that answers like OVOS."""
import json
import re
import time

import pytest

from emkay_terminal import Session
from emkay_terminal.host import Host
from emkay_terminal.overlay import Overlay

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class FakeBus:
    """send/listen like host.Bus; a sentence is answered as a skill would."""

    def __init__(self):
        self.sent, self.fns = [], []

    def send(self, t, data=None, context=None):
        self.sent.append((t, data or {}))
        self.deliver({"type": t, "data": data or {}, "context": context or {}})
        if t == "recognizer_loop:utterance":
            if "time" in data["utterances"][0]:
                self.deliver({"type": "my-skill.test:time.intent_handler.start", "data": {"name": "TimeSkill.handle"}, "context": {}})
                self.deliver({"type": "speak", "data": {"utterance": "It's ten past five."}, "context": {}})
                self.deliver({"type": "ovos.utterance.handled", "data": {}, "context": {}})
            elif "weather" in data["utterances"][0]:
                # today's OVOS speaks with ovos.utterance.speak
                self.deliver({"type": "ovos.utterance.speak", "data": {"utterance": "Sunny."}, "context": {}})
                self.deliver({"type": "ovos.utterance.handled", "data": {}, "context": {}})
            else:
                self.deliver({"type": "complete_intent_failure", "data": {}, "context": {}})

    def deliver(self, m):
        for fn in list(self.fns):
            fn(m)

    def listen(self, fn):
        self.fns.append(fn)
        return lambda: self.fns.remove(fn)


class FakeHost(Host):
    name = "test"
    title = "T E S T   T E R M I N A L"
    face = False
    skills_folder = "/opt/test/skills"

    def __init__(self, skills):
        super().__init__("en")
        self._skills, self.fake_bus, self.timers, self.restarted = skills, FakeBus(), [], False
        self.started = time.time() - 3725

    def skill_dirs(self):
        return dict(self._skills)

    def version(self):
        return "Test 1.0"

    def bus(self):
        return self.fake_bus

    def every(self, seconds, fn):
        self.timers.append(fn)
        return lambda: fn in self.timers and self.timers.remove(fn)

    def logs(self, lines=200):
        return ["core: 2026-12-12 10:00:00 - OVOS - x:y:1 - INFO - started",
                "core: 2026-12-12 10:00:01 - OVOS - intent:z:2 - ERROR - intent failed"][-lines:]

    def device(self):
        return {"platform": "Browser test", "cores": 8,
                "memory": {"python": {"total": 2 << 30, "used": 600 << 20, "note": "WebAssembly"}},
                "storage": [{"name": "Emkay", "total": 10 << 30, "used": 3 << 30}]}

    def processes(self):
        return [{"pid": 1, "name": "ovos-core", "what": "skills, intents", "since": time.time() - 60}]

    def services(self):
        return [{"name": "ovos", "active": True, "since": time.time() - 120}]

    def restart(self):
        self.restarted = True
        return True


@pytest.fixture
def term(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    skill = tmp_path / "site" / "my_skill"
    (skill / "locale" / "en-us").mkdir(parents=True)
    (skill / "locale" / "en-us" / "skill.json").write_text(json.dumps({"name": "My Skill", "examples": ["what time is it"]}))
    screen = []
    s = Session(screen.append, host=FakeHost({"my-skill.test": str(skill)}), lang="en",
                overlay=Overlay(str(tmp_path / "ov")), history_file=None)
    s.fs.home = s.fs.cwd = str(tmp_path)

    def run(line):
        screen.clear()
        s.feed(line + "\r")
        out = ANSI.sub("", "".join(screen)).replace("\r\n", "\n")
        return out.split("\n", 1)[1] if "\n" in out else out
    s.run, s.screen_log = run, screen
    return s


def test_title_and_skills_folder_from_the_host(term):
    term.start()
    out = "".join(term.screen_log)
    assert "T E S T   T E R M I N A L" in out and "◉" not in out
    assert "my-skill.test" in term.run("ls /opt/test/skills")
    assert "test" in term.run("ls /opt")


def test_say_to(term):
    out = term.run('ovos-say-to "what time is it"')
    assert "» It's ten past five." in out and "answered by TimeSkill.handle" in out
    assert term.fg is None                      # handled: the prompt is back
    assert "Nothing understood that." in term.run('ovos-say-to "blah"')
    assert "» Sunny." in term.run('ovos-say-to "what is the weather"')


def test_say_to_a_skill_that_asks_back(term):
    """A joke waits for "who's there?": the prompt comes back to answer, and the answer's own
    line ends when the skill has said what it says to it – not when the answer was taken."""
    bus = term.host.fake_bus

    def say(t, data=None, context=None):
        if t != "recognizer_loop:utterance":
            return
        s = data["utterances"][0]
        if s == "tell me a joke":
            bus.deliver({"type": "mycroft.skill.handler.start", "data": {"name": "Joke.tell"}, "context": {}})
            bus.deliver({"type": "speak", "data": {"utterance": "Knock knock!"}, "context": {}})
            bus.deliver({"type": "joke-skill.get_response.waiting", "data": {}, "context": {}})
        else:
            bus.deliver({"type": "ovos.utterance.handled", "data": {}, "context": {}})
            assert term.fg is not None                    # taken, but the skill hasn't answered yet
            bus.deliver({"type": "speak", "data": {"utterance": "Ha ha!"}, "context": {}})
            bus.deliver({"type": "mycroft.skill.handler.complete", "data": {"name": "Other.converse"}, "context": {}})
            assert term.fg is not None                    # another skill's
            bus.deliver({"type": "mycroft.skill.handler.complete", "data": {"name": "Joke.tell"}, "context": {}})
    bus.send = say
    out = term.run('ovos-say-to "tell me a joke"')
    assert "» Knock knock!" in out and "waiting for your answer" in out and term.fg is None
    assert "» Ha ha!" in term.run('ovos-say-to "who is there"')
    assert term.fg is None and not term.asked


def test_say_to_on_a_bus_that_sends_both_names(term):
    """OVOS on the alpha channel sends a message under its old and its
    ovos.* name: the answer is shown once, and an ovos.* "nobody understood"
    ends it as the old one does."""
    bus = term.host.fake_bus
    send = bus.send

    def alpha(t, data=None, context=None):
        if t != "recognizer_loop:utterance":
            return send(t, data, context)
        bus.sent.append((t, data or {}))
        if "weather" in data["utterances"][0]:
            for name in ("ovos.utterance.speak", "speak"):
                bus.deliver({"type": name, "data": {"utterance": "Sunny."}, "context": {"s": 1}})
            bus.deliver({"type": "ovos.utterance.handled", "data": {}, "context": {}})
        else:
            bus.deliver({"type": "ovos.intent.unmatched", "data": {}, "context": {}})
    bus.send = alpha
    assert term.run('ovos-say-to "what is the weather"').count("» Sunny.") == 1
    assert "Nothing understood that." in term.run('ovos-say-to "blah"')
    assert term.fg is None


def test_a_sentence_is_offered_to_the_assistant(term):
    assert 'Did you mean: ovos-say-to "what time is it"' in term.run("what time is it")


def test_speak_and_listen(term):
    term.run('ovos-speak "hello there"')
    assert ("speak", {"utterance": "hello there", "lang": "en"}) in term.host.fake_bus.sent
    term.run("ovos-listen")
    assert term.host.fake_bus.sent[-1][0] == "mycroft.mic.listen"


def test_config(term, tmp_path, monkeypatch):
    import emkay_terminal.commands.ovos as ov
    conf_file = tmp_path / "mycroft.conf"
    monkeypatch.setattr(ov, "_user_conf_path", lambda: str(conf_file))
    out = term.run("ovos-config set tts.module ovos-tts-plugin-piper")
    assert "tts.module" in out
    assert json.loads(conf_file.read_text())["tts"]["module"] == "ovos-tts-plugin-piper"
    assert term.host.fake_bus.sent[-1][0] == "configuration.updated"


def test_logs_skills_commands(term):
    assert "intent failed" in term.run("ologs -l error") and "started" not in term.run("ologs -l error")
    assert "intent failed" in term.run("ologs intent")
    assert "my-skill.test" in term.run("ls-skills")
    assert "what time is it" in term.run("ovos-commands")


def test_system(term):
    assert "Emkay" in term.run("df -h") and "3.0G" in term.run("df -h")
    out = term.run("free")
    assert "Python" in out and "WebAssembly" in out
    assert "up 1h 2m" in term.run("uptime")
    assert term.run("nproc").split()[0] == "8"
    import platform
    assert term.run("uname").split()[0] == platform.uname().system
    assert platform.uname().machine in term.run("uname -a")
    assert "ovos-core" in term.run("ps")
    assert "active (running)" in term.run("systemctl status")
    term.run("du -sh .")


def test_kill_and_reboot(term):
    out = term.run("kill my-skill.test")
    assert "stopped until the next start" in out
    assert term.host.fake_bus.sent[-1] == ("skillmanager.deactivate", {"skill": "my-skill.test"})
    term.run("reboot")
    assert term.fg is not None
    term.feed("y")
    assert term.host.restarted and term.fg is None


def test_top(term):
    term.run("top")
    assert term.fg is not None
    term.host.fake_bus.deliver({"type": "speak", "data": {}, "context": {}})
    term.screen_log.clear()
    term.host.timers[-1]()
    assert "speak" in ANSI.sub("", "".join(term.screen_log))
    term.feed("q")
    assert term.fg is None


def test_ls_skills_takes_the_versions_from_the_entry_points(term, monkeypatch):
    """Not a search through every installed package for each skill (35 s in a house)."""
    monkeypatch.setattr(type(term.host), "skill_versions", lambda self: {"my-skill.test": "1.2.3"}, raising=False)
    from emkay_terminal.commands import ovos
    monkeypatch.setattr(ovos, "_version_of", lambda *a: 1 / 0)
    out = term.run("ls-skills")
    assert "my-skill.test" in out and "1.2.3" in out
