"""nano (alias edit): a small editor in the terminal (terminal#5).

Arrows, Home/End, PgUp/PgDn, Enter, Backspace/Delete; Ctrl+S saves, Ctrl+X
exits (and asks when there are unsaved changes), Ctrl+K cuts the line and
Ctrl+U pastes it, Ctrl+F (or Ctrl+W, where the browser lets it through)
searches, Ctrl+G shows the keys. Saving goes through the terminal's files,
so an edit inside an installed skill lands in the overlay.

A JSON or YAML file is checked before it is saved (terminal#38): if it is
broken, nano says where in plain words, moves there and asks before saving it
anyway. Alt+Y shows a JSON file as YAML and Alt+J shows it as JSON again
(terminal#39) – it is always saved in the file's own format.
"""
import os

from .. import check, highlight, style
from . import App, UsageError, command, options

TAB = 4


class Nano(App):
    def __init__(self, ctx, path, text):
        self.ctx, self.path, self.t = ctx, path, ctx.t
        self.lines = text.split("\n") if text else [""]
        if len(self.lines) > 1 and self.lines[-1] == "" and text.endswith("\n"):
            self.lines.pop()
            self.newline = True
        else:
            self.newline = bool(text.endswith("\n")) or not text
        self.y = self.x = 0
        self.top = self.left = 0
        self.modified = False
        self.cut = []
        self.last_cut = False
        self.prompt = None        # (label, text, on_done) while asking
        self.message = ""
        self.syntax = None        # set by nano(): python, json, ovos … or None
        self.kind = check.kind_of(path, text)   # the file's format: json, yaml or None
        self.view = self.kind                   # what it is shown as (Alt+Y / Alt+J)
        self._states = []         # [(line, state after it)] – Python's strings over lines

    # -- the screen ---------------------------------------------------------------------

    def start(self, session):
        self.s = session
        session.raw("\x1b[?1049h")
        self.message = self.t("nano.opened", n=len(self.lines))
        self.draw()

    @property
    def rows(self):
        return max(1, self.s.rows - 4)    # title, status, two help lines

    def _scroll(self):
        if self.y < self.top:
            self.top = self.y
        elif self.y >= self.top + self.rows:
            self.top = self.y - self.rows + 1
        col = self._col()
        width = max(10, self.s.cols - 1)
        if col < self.left:
            self.left = max(0, col - 10)
        elif col >= self.left + width:
            self.left = col - width + 10

    def _col(self):
        return len(self.lines[self.y][:self.x].expandtabs(TAB))

    def draw(self):
        self._scroll()
        cols = self.s.cols
        name = self.ctx.fs.show(self.path)
        title = f"  nano  {name}" + (f"  [{self.t('nano.modified')}]" if self.modified else "")
        if self.view != self.kind:
            title += f"  [{self.t('nano.shown_as', view=self.view.upper(), kind=self.kind.upper())}]"
        out = ["\x1b[?25l\x1b[H", "\x1b[7m" + title[:cols].ljust(cols) + "\x1b[0m"]
        state = self._state_at(self.top) if self.syntax else None
        for i in range(self.rows):
            n = self.top + i
            if n >= len(self.lines):
                out.append("\r\n\x1b[K")
                continue
            full = self.lines[n].expandtabs(TAB)
            if self.syntax:
                found, state = highlight.spans(self.syntax, full, state)
                out.append("\r\n\x1b[K" + highlight.paint(full, found, self.left, cols))
            else:
                out.append("\r\n\x1b[K" + full[self.left:self.left + cols])
        if self.prompt:
            label, text, _ = self.prompt
            status = f"\x1b[7m{label}: {text}\x1b[0m"
        else:
            status = f"{style.DIM}{self.message}{style.OFF}" if self.message else ""
        out.append("\r\n\x1b[K" + status)
        for line in (self.t("nano.keys1"), self.t("nano.keys2")):
            out.append("\r\n\x1b[K" + style.DIM + line[:cols] + style.OFF)
        if self.prompt:
            row, col = self.rows + 2, len(self.prompt[0]) + 3 + len(self.prompt[1])
        else:
            row, col = self.y - self.top + 2, self._col() - self.left + 1
        out.append(f"\x1b[{row};{col}H\x1b[?25h")
        self.s.raw("".join(out))

    def _state_at(self, n):
        """The highlighter's state at the start of line n, reusing what is known."""
        if self.syntax != "python":
            return None
        state = None
        for i in range(n):
            line = self.lines[i]
            if i < len(self._states) and self._states[i][0] == line and self._states[i][1] == state:
                state = self._states[i][2]
                continue
            del self._states[i:]
            after = highlight.spans("python", line.expandtabs(TAB), state)[1]
            self._states.append((line, state, after))
            state = after
        return state

    def resize(self, cols, rows):
        self.draw()

    # -- keys -----------------------------------------------------------------------------

    def key(self, k):
        if self.prompt:
            return self._prompt_key(k)
        self.message = ""
        cut = False
        line = self.lines[self.y]
        if k == "ctrl-x":
            if self.modified:
                return self._ask(self.t("nano.save_ask"), "", self._exit_answer, yes_no=True)
            return self._done()
        elif k in ("ctrl-s", "ctrl-o"):
            if not self.save():
                return
        elif k in ("alt-y", "alt-j"):
            return self._show_as(check.YAML if k == "alt-y" else check.JSON)
        elif k in ("ctrl-f", "ctrl-w"):
            return self._ask(self.t("nano.search"), getattr(self, "_last_search", ""), self._search)
        elif k == "ctrl-g":
            self.message = self.t("nano.help")
        elif k == "ctrl-k":
            if not self.last_cut:
                self.cut = []
            self.cut.append(self.lines.pop(self.y))
            if not self.lines:
                self.lines = [""]
            self.y = min(self.y, len(self.lines) - 1)
            self.x = 0
            self.modified = cut = True
        elif k == "ctrl-u":
            if self.cut:
                self.lines[self.y:self.y] = list(self.cut)
                self.y += len(self.cut)
                self.x = 0
                self.modified = True
        elif k == "up":
            self.y = max(0, self.y - 1)
        elif k == "down":
            self.y = min(len(self.lines) - 1, self.y + 1)
        elif k == "left":
            if self.x:
                self.x -= 1
            elif self.y:
                self.y -= 1
                self.x = len(self.lines[self.y])
        elif k == "right":
            if self.x < len(line):
                self.x += 1
            elif self.y < len(self.lines) - 1:
                self.y, self.x = self.y + 1, 0
        elif k == "home":
            self.x = 0
        elif k == "end":
            self.x = len(line)
        elif k == "pgup":
            self.y = max(0, self.y - self.rows)
        elif k == "pgdn":
            self.y = min(len(self.lines) - 1, self.y + self.rows)
        elif k == "enter":
            indent = line[:len(line) - len(line.lstrip(" \t"))]
            self.lines[self.y:self.y + 1] = [line[:self.x], indent + line[self.x:]]
            self.y, self.x = self.y + 1, len(indent)
            self.modified = True
        elif k == "backspace":
            if self.x:
                self.lines[self.y] = line[:self.x - 1] + line[self.x:]
                self.x -= 1
                self.modified = True
            elif self.y:
                prev = self.lines[self.y - 1]
                self.lines[self.y - 1:self.y + 1] = [prev + line]
                self.y, self.x = self.y - 1, len(prev)
                self.modified = True
        elif k == "delete":
            if self.x < len(line):
                self.lines[self.y] = line[:self.x] + line[self.x + 1:]
                self.modified = True
            elif self.y < len(self.lines) - 1:
                self.lines[self.y:self.y + 2] = [line + self.lines[self.y + 1]]
                self.modified = True
        elif k == "tab":
            self._insert("    " if self.path.endswith(".py") else "\t")
        elif len(k) == 1:
            self._insert(k)
        self.last_cut = cut
        self.x = min(self.x, len(self.lines[self.y]))
        self.draw()

    def _insert(self, text):
        line = self.lines[self.y]
        self.lines[self.y] = line[:self.x] + text + line[self.x:]
        self.x += len(text)
        self.modified = True

    # -- asking -----------------------------------------------------------------------------

    def _ask(self, label, text, on_done, yes_no=False):
        self.prompt = (label, text, on_done)
        self._yes_no = yes_no
        self.draw()

    def _prompt_key(self, k):
        label, text, on_done = self.prompt
        if self._yes_no:
            # yes in the terminal's languages: y, j (da/de/nb/sv/nl), s (es/ca/gl/it/pt), o (fr), b (eu)
            if k.lower() in ("y", "j", "s", "o", "b", "n", "e", "c") or k in ("ctrl-c", "esc"):
                self.prompt = None
                on_done(k.lower() if len(k) == 1 else "c")
            return
        if k == "enter":
            self.prompt = None
            on_done(text)
        elif k in ("ctrl-c", "esc"):
            self.prompt = None
            self.message = self.t("nano.cancelled")
            self.draw()
        elif k == "backspace":
            self.prompt = (label, text[:-1], on_done)
            self.draw()
        elif len(k) == 1:
            self.prompt = (label, text + k, on_done)
            self.draw()

    def _exit_answer(self, answer):
        if answer in ("y", "j", "s", "o", "b"):
            if self.save(then=self._done):
                return self._done()
            return
        elif answer in ("n", "e"):     # e: ez (eu)
            return self._done()
        self.draw()

    def _search(self, text):
        self._last_search = text
        if not text:
            return self.draw()
        n = len(self.lines)
        for i in range(n + 1):
            y = (self.y + i) % n
            start = self.x + 1 if i == 0 else 0
            found = self.lines[y].lower().find(text.lower(), start)
            if found >= 0:
                self.y, self.x = y, found
                break
        else:
            self.message = self.t("nano.not_found", text=text)
        self.draw()

    # -- saving and leaving -----------------------------------------------------------------

    def _text(self):
        return "\n".join(self.lines) + ("\n" if self.newline else "")

    def _go(self, found):
        """Move to where a check found a problem, and say what it is."""
        self.y = max(0, min(found.line - 1, len(self.lines) - 1))
        self.x = max(0, min(found.col - 1, len(self.lines[self.y])))
        self.message = found.say(self.t)

    def _show_as(self, view):
        """Alt+Y / Alt+J: show the file as YAML or JSON; it is still saved as itself."""
        if self.kind is None or not check.can_switch():
            self.message = self.t("nano.no_switch")
            return self.draw()
        if view == self.view:
            return self.draw()
        text = self._text()
        found = check.problem(self.view, text)
        if found:
            self._go(found)
            self.message = self.t("nano.fix_first", why=self.message)
            return self.draw()
        data = check.load(self.view, text)
        self._like = text if self.view == check.JSON else getattr(self, "_like", "")
        new = check.dump(view, data, like=getattr(self, "_like", ""))
        self.lines = new.split("\n")
        if self.lines[-1] == "":
            self.lines.pop()
        self.newline = True
        self.view, self.syntax = view, view
        self.y = self.x = self.top = self.left = 0
        self._states = []
        self.message = (self.t("nano.as_other", view=view.upper(), kind=self.kind.upper())
                        if view != self.kind else self.t("nano.as_own", kind=self.kind.upper()))
        self.draw()

    def save(self, force=False, then=None) -> bool:
        """Save; a broken JSON/YAML file asks first (then: what to do after saving anyway)."""
        text = self._text()
        found = check.problem(self.view, text) if self.view else None
        if found and self.view != self.kind:
            # it can't be turned back into the file's own format while it is broken
            self._go(found)
            self.message = self.t("nano.fix_first", why=self.message)
            self.draw()
            return False
        if found and not force:
            self._go(found)
            why = self.message
            self._ask(why + " – " + self.t("nano.save_anyway"), "",
                      lambda a: self._save_anyway(a, then), yes_no=True)
            return False
        if self.view != self.kind:
            text = check.dump(self.kind, check.load(self.view, text), like=getattr(self, "_like", ""))
        try:
            self.ctx.fs.write_text(self.path, text)
        except OSError as e:
            self.message = self.t("cant_write", path=self.ctx.fs.show(self.path), why=e.strerror or str(e))
            return False
        self.modified = False
        self.message = self.t("nano.saved", n=len(self.lines))
        if self.view != self.kind:
            self.message += " " + self.t("nano.saved_as", kind=self.kind.upper())
        self.saved = True
        return True

    def _save_anyway(self, answer, then):
        if answer in ("y", "j", "s", "o", "b") and self.save(force=True):
            if then:
                return then()
        elif answer not in ("y", "j", "s", "o", "b"):
            self.message = self.t("nano.not_saved")
        self.draw()

    def _done(self):
        self.s.raw("\x1b[?1049l")
        if getattr(self, "saved", False):
            sid = _skill_of(self.ctx, self.path)
            if sid:
                self.s.screen(self.t("nano.reload_hint", skill=sid) + "\n")
        self.s.app_done(0)


def _skill_of(ctx, path):
    """The skill a file belongs to, if any (for the hint to reload it)."""
    vpath = ctx.fs.abs(path)
    root = ctx.fs.SKILLS + "/"
    if vpath.startswith(root):
        return vpath[len(root):].split("/")[0]
    real = os.path.realpath(ctx.fs.real(vpath) or "")
    for sid, folder in ctx.fs.skills().items():
        if real.startswith(os.path.realpath(folder) + os.sep):
            return sid
    return None


@command("nano", group="files", usage="nano [-Y python|json|yaml|markdown|shell|ovos|none] <file>",
         aliases=("edit",))
def nano(ctx, args):
    opts, paths = options(args, values="Y", long={"syntax": "Y"})
    syntax = opts.get("Y")
    if syntax and syntax not in highlight.SYNTAXES + ("none",):
        raise UsageError(syntax)
    if not paths:
        ctx.err(ctx.t("missing", cmd="nano"))
        return 1
    path = paths[0]
    if ctx.fs.exists(path) and ctx.fs.isdir(path):
        ctx.err(ctx.t("is_dir", cmd="nano", path=path))
        return 1
    if hasattr(ctx.host, "edit") and ctx.host.edit(ctx.fs.abs(path)):   # Emkay Code: VS Code's editor
        return 0
    text = ctx.fs.read_text(path) if ctx.fs.exists(path) else ""
    if not ctx.tty:
        ctx.err(ctx.t("not_here", what="nano |"))
        return 1
    editor = Nano(ctx, ctx.fs.abs(path), text)
    editor.syntax = None if syntax == "none" else (syntax or editor.kind or highlight.syntax_for(path))
    return editor
