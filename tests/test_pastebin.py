"""pastebin (#43): cleaned, asked, sent to paste.gg, the link on the clipboard, and deleted again."""
import json

from test_terminal import term  # noqa: F401 – the fixture

from emkay_terminal.commands import pastebin as P


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, body=None, headers=None):
        self.calls.append((method, url, body, headers))
        if method == "POST":
            return 201, {"status": "success", "result": {"id": "abc123", "deletion_key": "k3y"}}
        return 204, None


def test_cleaned_asked_sent_and_on_the_clipboard(term, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(P, "_http", fake)
    clip = []
    term.host.clipboard_write = lambda text: clip.append(text) or True
    with open(term.tmp / "log.txt", "w") as f:
        f.write("Speak: hello\nmail me at a@b.dk from 192.168.1.7\nkey=sk-123456\n")
    out = term.run("pastebin log.txt")
    assert "3 lines" in out and "send it to paste.gg?" in out
    term.feed("y")
    sent = fake.calls[0][2]["files"][0]["content"]["value"]
    assert "a@b.dk" not in sent and "192.168.1.7" not in sent and "sk-123456" not in sent
    assert fake.calls[0][2]["visibility"] == "unlisted" and fake.calls[0][2]["expires"]
    assert clip == ["https://paste.gg/p/anonymous/abc123"]
    assert "abc123" in term.run("pastebin --list")


def test_no_means_nothing_leaves(term, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(P, "_http", fake)
    term.run("echo hi | pastebin")
    term.feed("n")
    assert fake.calls == []


def test_yes_and_delete(term, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(P, "_http", fake)
    out = term.run("echo hi | pastebin -y -e 1d")
    assert "Sent: https://paste.gg/p/anonymous/abc123 (gone after 1d)" in out
    out = term.run("pastebin --delete https://paste.gg/p/anonymous/abc123")
    assert "Deleted" in out
    method, url, _, headers = fake.calls[-1]
    assert method == "DELETE" and url.endswith("/abc123") and headers["Authorization"] == "Key k3y"
    assert "No pastes" in term.run("pastebin --list")
    kept = json.load(open(term.tmp / ".local/share/emkay-terminal/pastes.json"))
    assert kept == []


def test_nothing_to_send_and_a_bad_expiry(term):
    assert "Nothing to send" in term.run("pastebin")
    assert "Usage" in term.run("echo hi | pastebin -e 2y") or "usage" in term.run("echo hi | pastebin -e 2y").lower()
