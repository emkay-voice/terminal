"""open, issue, discuss, emkay debug and Tab for arguments (#23)."""
import urllib.parse

import pytest

from test_ovos_system import term  # noqa: F401 – the fixture

from emkay_terminal.commands import share
from emkay_terminal.commands.debug import redact


@pytest.fixture
def t(term, monkeypatch):
    run = term.run
    term.run = lambda line: run(line).rsplit("\remkay@", 1)[0]
    term.opened = []
    term.host.open_url = lambda url: term.opened.append(url) or True
    monkeypatch.setattr(share, "_repos", lambda: ["emkay", "terminal", "ovos-skill-hello-example"])
    return term


def _q(url):
    return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}


def test_issue_defaults_to_emkay_and_fills_in_the_body(t):
    t.run("echo 'ERROR boom' | issue 'It fails'")
    url = t.opened[-1]
    assert url.startswith("https://github.com/emkay-voice/emkay/issues/new?")
    q = _q(url)
    assert q["title"] == "It fails" and "ERROR boom" in q["body"] and "```" in q["body"]


def test_issue_to_a_named_repo(t):
    t.run("issue terminal 'Tab is odd'")
    assert t.opened[-1].startswith("https://github.com/emkay-voice/terminal/issues/new?")
    t.run("issue OpenVoiceOS/ovos-core 'x'")
    assert "github.com/OpenVoiceOS/ovos-core/issues/new" in t.opened[-1]


def test_discuss_uses_emkays_categories(t):
    t.run("discuss 'How do I'")
    q = _q(t.opened[-1])
    assert t.opened[-1].startswith("https://github.com/orgs/emkay-voice/discussions/new?") and q["category"] == "emkay-help"
    t.run("discuss -c ideas 'An idea'")
    assert _q(t.opened[-1])["category"] == "ideas"
    assert "emkay-help" in t.run("discuss --list")


def test_a_long_body_goes_on_the_clipboard(t):
    box = {}
    t.host.clipboard_write = lambda text: box.update(text=text) or True
    t.run("echo " + "x" * 20000 + " | issue 'Long'")
    assert len(t.opened[-1]) <= share.MAX_URL and len(box["text"]) > 20000


def test_open_without_a_browser_shows_the_address(t):
    t.host.open_url = lambda url: None
    assert "https://emkay.ai" in t.run("open emkay.ai")


def test_tab_completes_repos_categories_and_skills(t):
    t.feed("issue ter\t")
    assert t.line == "issue terminal "
    t.line, t.pos = "", 0
    t.feed("discuss -c ide\t")
    assert t.line == "discuss -c ideas "
    t.line, t.pos = "", 0
    t.feed("kill my-\t")
    assert t.line == "kill my-skill.test "
    t.line, t.pos = "", 0
    t.feed("git clone github.com/emkay-voice/ovos\t")
    assert t.line == "git clone github.com/emkay-voice/ovos-skill-hello-example "
    t.line, t.pos = "", 0
    t.feed("emkay sk\t")
    assert t.line == "emkay skills "


def test_debug_takes_out_what_is_private():
    log = 'INFO Utterance: "turn on the lights in Sonia\'s room" from 192.168.1.20 key: abc123 mail a@b.dk'
    out = redact(log)
    assert "Sonia" not in out and "192.168" not in out and "abc123" not in out and "a@b.dk" not in out
    assert "Sonia" in redact(log, keep_said=True)


def test_emkay_debug(t):
    out = t.run("emkay debug")
    assert "Emkay debug" in out and "my-skill.test" in out and "intent failed" in out
    assert "Took out what was said" in out
