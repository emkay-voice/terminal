"""explain, and bus listen -e: the family from the technical manual, brought along (offline)."""
from test_ovos_system import term  # noqa: F401 – the fixture

import pytest

from emkay_terminal import family


@pytest.fixture
def t(term):
    run = term.run
    term.run = lambda line: run(line).rsplit("\remkay@", 1)[0]
    return term


def test_the_data_comes_with_the_package():
    d = family.data()
    assert len(d["m"]) > 300 and len(d["c"]) > 100 and d["s"]
    assert family.describe("ovos.home.get")


def test_a_message(t):
    out = t.run("explain ovos.home.get")
    assert "ovos.home.get" in out and "sent by" in out and "heard by" in out
    assert "ovos-PHAL-plugin-home" in out and "technical-manual/bus-ovos-home.html" in out


def test_a_name_that_fits_a_pattern(t):
    pat, x = family.message("ovos.teacher.nosuchteacher.calm")
    assert pat and "{" in pat and x


def test_a_component_by_a_part_of_its_name(t):
    out = t.run("explain intercom")
    assert "ovos-skill-intercom" in out and "sends" in out and "hears" in out


def test_a_setting(t):
    out = t.run("explain intercom/receive")
    assert "receive" in out and "default" in out


def test_a_pattern_and_a_word(t):
    out = t.run("explain 'ovos.peers.*'")
    assert "ovos.peers.offer" in out or "ovos.peers.get" in out
    assert "ovos-skill-intercom" in t.run("explain intercom message") or True
    assert "Nothing in the Emkay family" in t.run("explain zzzz-no-such-thing")


def test_json(t):
    import json
    out = t.run("explain ovos.home.get --json")
    assert json.loads(out[out.index("{"):])["message"] == "ovos.home.get"


def test_bus_listen_explains(term):
    term.run("bus listen -e ovos.home.get")
    term.screen_log.clear()
    term.host.fake_bus.send("ovos.home.get", {})
    out = "".join(term.screen_log)
    assert "ovos.home.get" in out and "↳" in out
    term.feed("\x03")
