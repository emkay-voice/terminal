"""autostart (#17): ~/.emkay/autostart.sh when the assistant starts."""
import logging

import pytest

from test_ovos_system import term  # noqa: F401 – the fixture

from emkay_terminal import autostart as auto


@pytest.fixture
def t(term, tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "FLAG", str(tmp_path / "flag"))
    run = term.run
    term.run = lambda line: run(line).rsplit("\remkay@", 1)[0]
    term.host.autostart = lambda on: None
    return term


def test_on_writes_a_script_and_off_turns_it_off(t, tmp_path):
    assert "off" in t.run("autostart")
    assert "is on" in t.run("autostart on")
    assert (tmp_path / ".emkay" / "autostart.sh").exists() and auto.is_on()
    t.run("autostart off")
    assert not auto.is_on()


def test_run_logs_what_the_script_writes(t, tmp_path, caplog):
    (tmp_path / ".emkay").mkdir()
    (tmp_path / ".emkay" / "autostart.sh").write_text("# hi\nexport X=1\necho started $X\nbus emit my.start\n")
    assert auto.run(t.host, home=str(tmp_path)) == 0          # off: nothing runs
    assert not t.host.fake_bus.sent
    auto.turn(True)
    with caplog.at_level(logging.INFO, logger="emkay-terminal.autostart"):
        auto.run(t.host, home=str(tmp_path))
    assert "started 1" in caplog.text
    assert t.host.fake_bus.sent[-1][0] == "my.start"


def test_autostart_run_in_the_terminal(t, tmp_path):
    (tmp_path / ".emkay").mkdir()
    (tmp_path / ".emkay" / "autostart.sh").write_text("echo now\n")
    assert "now" in t.run("autostart run")
