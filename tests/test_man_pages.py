"""The man pages as Markdown, for the manual (python -m emkay_terminal.docs man DIR)."""
import os

from emkay_terminal import docs


def test_every_command_gets_a_page(tmp_path):
    n = docs.write_man_pages(str(tmp_path))
    names = set(os.listdir(tmp_path))
    assert n == len(names) > 80
    page = (tmp_path / "xray.md").read_text()
    assert page.startswith("# xray") and "## DESCRIPTION" in page and "## EXAMPLES" in page
    assert "[bus](bus.md)" in page and "../15-terminal.md" in page
    # every link in SEE ALSO goes to a page that is there
    import re
    for name in names:
        for target in re.findall(r"\]\(([a-z0-9_+-]+\.md)\)", (tmp_path / name).read_text()):
            assert target in names, (name, target)


def test_gone_pages_are_taken_away(tmp_path):
    (tmp_path / "old-command.md").write_text("# gone")
    docs.write_man_pages(str(tmp_path))
    assert not (tmp_path / "old-command.md").exists()


def test_the_list_links_to_the_pages():
    listing = docs.commands_markdown(links="terminal/")
    assert "[`xray`](terminal/xray.md)" in listing
