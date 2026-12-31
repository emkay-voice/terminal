"""ovos-ask, ovos-wait-for, ovos-stop, ovos-status: what a test or demo script is made of."""
from test_ovos_system import term  # noqa: F401


def status(term):  # noqa: F811
    return term.env["?"]


def answering(term, *messages):  # noqa: F811
    """A sentence is answered with these."""
    bus, send = term.host.fake_bus, term.host.fake_bus.send

    def on_send(t, data=None, context=None):
        send(t, data, context) if t != "recognizer_loop:utterance" else bus.sent.append((t, data))
        if t == "recognizer_loop:utterance":
            for m in messages:
                bus.deliver({"context": {}, "data": {}, **m})
    bus.send = on_send


MATCHED = {"type": "ovos.intent.matched", "data": {"skill_id": "ovos-skill-date-time.openvoiceos"}}
SAID = {"type": "ovos.utterance.speak", "data": {"utterance": "It's ten o'clock."}}
HANDLED = {"type": "ovos.utterance.handled"}


def test_say_to_tells_a_script_that_nobody_understood(term):  # noqa: F811
    term.run('ovos-say-to "blah"')
    assert status(term) == "1"
    term.run('ovos-say-to "what time is it"')
    assert status(term) == "0"
    assert "sorry" in term.run('say-to "blah" || echo sorry')


def test_ask(term):  # noqa: F811
    answering(term, MATCHED, SAID, HANDLED)
    out = term.run('ovos-ask "what time is it" --skill date-time --expect "O\'CLOCK"')
    assert "» It's ten o'clock." in out and "✗" not in out and status(term) == "0" and term.fg is None


def test_ask_waits_a_moment_before_it_says_it_was_wrong(term):  # noqa: F811
    """On a real machine the last answer can be handled after the message that ends the turn."""
    answering(term, HANDLED, MATCHED, SAID)
    term.run('ovos-ask "what time is it" --expect "o\'clock"')
    assert term.fg is not None
    term.host.timers[-1]()
    assert status(term) == "0" and term.fg is None


def test_ask_wrong(term):  # noqa: F811
    answering(term, MATCHED, SAID, HANDLED)
    term.run('ovos-ask "what time is it" --skill weather --expect rain')
    term.host.timers[-1]()
    out = "".join(term.screen_log)
    assert "It should have been weather, but it was ovos-skill-date-time.openvoiceos." in out
    assert "No answer with “rain” in it." in out and status(term) == "1"
    answering(term, {"type": "complete_intent_failure"})
    assert "Nothing understood that." in term.run("ask blah") and status(term) == "1"


def test_ask_too_late(term):  # noqa: F811
    answering(term)
    term.run('ovos-ask "hello" --timeout 5')
    assert term.fg is not None
    term.host.timers[0]()
    assert "5 seconds went by." in "".join(term.screen_log) and status(term) == "1" and term.fg is None


def test_ask_in_another_language(term):  # noqa: F811
    answering(term, SAID, HANDLED)
    term.run('ovos-ask "hvad er klokken" da-dk')
    assert term.host.fake_bus.sent[-1][1] == {"utterances": ["hvad er klokken"], "lang": "da-dk"}


def test_wait_for_does_not_miss_a_quick_answer(term):  # noqa: F811
    answering(term, SAID, HANDLED)
    out = term.run('ovos-wait-for speak --match "O\'clock" -- ovos-say-to "what time is it" | jq -r .data.utterance')
    assert "» It's ten o'clock." in out                         # the command's own, on the screen
    assert out.split("\n").count("It's ten o'clock.") == 1      # the message, down the pipe
    assert status(term) == "0" and term.fg is None and not term.host.fake_bus.fns


def test_wait_for_lets_the_command_finish(term):  # noqa: F811
    answering(term, SAID)
    term.run('ovos-wait-for speak -- ovos-say-to "what time is it"')
    assert term.fg is not None                                  # it came, but say-to isn't done
    term.host.fake_bus.deliver({"type": "ovos.utterance.handled", "data": {}, "context": {}})
    assert term.fg is None and status(term) == "0"


def test_wait_for(term):  # noqa: F811
    bus = term.host.fake_bus
    term.run("wait-for foo --match two && echo went on")
    bus.deliver({"type": "foo", "data": {"n": "one"}, "context": {}})
    assert term.fg is not None
    bus.deliver({"type": "foo", "data": {"n": "two"}, "context": {}})
    out = "".join(term.screen_log)
    assert '"n": "two"' in out and '"one"' not in out and "went on" in out
    term.run("ovos-wait-for foo --timeout 5")
    term.host.timers[-1]()
    assert status(term) == "1" and term.fg is None
    assert "usage" in term.run("ovos-wait-for").lower() and status(term) == "2"
    term.run("ovos-wait-for foo -- sh a.sh")                    # its lines would wait for this
    assert status(term) == "2" and term.fg is None


def test_stop(term):  # noqa: F811
    term.run("stop")
    assert term.host.fake_bus.sent[-1][0] == "mycroft.stop"


def services(term, states):  # noqa: F811
    bus = term.host.fake_bus

    def send(t, data=None, context=None):
        name = t.split(".")[1]
        if states.get(name) is not None:
            bus.deliver({"type": t + ".response", "data": {"status": states[name]}, "context": {}})
    bus.send = send


def test_status(term):  # noqa: F811
    services(term, {"skills": True, "audio": True, "voice": True})
    out = term.run("ovos-status")
    assert out.count("✓") == 3 and "voice: ready" in out and status(term) == "0" and term.fg is None
    services(term, {"skills": True, "audio": False})
    term.run("status")
    term.host.timers[-1]()
    out = "".join(term.screen_log)
    assert "audio: not ready" in out and "voice: no answer" in out and status(term) == "1"


def test_status_waits(term):  # noqa: F811
    states = {"skills": False}
    services(term, states)
    term.run("ovos-status skills --wait 60")
    term.host.timers[-1]()
    assert term.fg is not None
    states["skills"] = True
    term.host.timers[-1]()
    assert "skills: ready" in "".join(term.screen_log) and status(term) == "0" and term.fg is None


def test_the_names_of_ovos_own_tools(term):  # noqa: F811
    term.run("ovos-bus emit foo '{\"a\": 1}'")
    assert ("foo", {"a": 1}) in term.host.fake_bus.sent


def test_in_a_script(term, tmp_path):  # noqa: F811
    answering(term, MATCHED, SAID, HANDLED)
    (tmp_path / "demo.sh").write_text(
        'if ovos-ask "what time is it" --skill date-time; then echo right; else echo wrong; fi\n'
        'ovos-say-to "what time is it" && echo said\n')
    out = term.run("sh demo.sh")
    assert "right" in out and "said" in out and "wrong" not in out


def test_without_a_window_it_waits_for_what_takes_time(tmp_path, monkeypatch, capsys):
    """emkay-terminal demo.sh (cron, CI): it was gone before a sleep or an ovos-ask was done, with 0."""
    from emkay_terminal import cli
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "demo.sh").write_text("sleep 0.2\necho done\nfalse\n")
    assert cli.main([str(tmp_path / "demo.sh")]) == 1
    assert "done" in capsys.readouterr().out
    assert cli.main(["-c", "sleep 0.1 && false"]) == 1
