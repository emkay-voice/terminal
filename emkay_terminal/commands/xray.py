"""xray (terminal#36): what happened with a question – heard, understood by whom, said.

    xray                    the last question, the whole way
    xray -n 5               the last five
    xray -f                 each question as it happens (Ctrl+C stops)
    xray "sentence"         ask it, and see what happens
    xray why "sentence" <skill>   why didn't my skill take it?
    xray test [skill]       a skill's golden utterances: only the ones that go wrong
    … | xray                one sentence per line: a small routing test
    xray --json             the same as JSON, for jq

The trace is made from the bus, so it works on any OpenVoiceOS; who took a
sentence is judged by ovos-routing-judge when it is installed (the same verdict
as Emkay Code's tests, ovos-tui-client and the store's checks).
"""
import json
import os
import time

from .. import style
from . import Stream, UsageError, command, one_name, options, skill_ids

KEEP = 20          # questions kept
WAIT = 15.0        # seconds to wait for an answer
QUIET = 1.2        # after the end, a moment for a late speak


# -- recording ----------------------------------------------------------------------------

class Turn:
    def __init__(self, text, lang, t0):
        self.text, self.lang, self.t0 = text, lang, t0
        self.msgs = []        # the bus messages, as dicts
        self.steps = []       # (seconds after t0, kind, line)
        self.end = None       # when it was handled or not understood

    def add(self, m, now):
        self.msgs.append(m)
        step = _step(m)
        if step:
            self.steps.append((now - self.t0, *step))
        if m["type"] in ("ovos.utterance.handled", "complete_intent_failure", "mycroft.skill.handler.error"):
            self.end = self.end or now

    def done(self, now):
        return self.end is not None and now - self.end >= QUIET or now - self.t0 > WAIT

    def as_dict(self):
        return {"text": self.text, "lang": self.lang, "time": self.t0,
                "steps": [{"at": round(at, 3), "kind": k, "line": line} for at, k, line in self.steps],
                **_verdict(self)}


class Recorder:
    """Every question on the bus, from when the terminal started (Session.start)."""

    def __init__(self, bus):
        self.turns, self.current, self.followers = [], None, []
        self._stop = bus.listen(one_name(self.on))     # each message once, under its old name

    def on(self, m):
        now = time.time()
        if m.get("type") == "recognizer_loop:utterance":
            d = m.get("data") or {}
            self.current = Turn(((d.get("utterances") or [""])[0]), d.get("lang", ""), now)
            self.turns = (self.turns + [self.current])[-KEEP:]
        elif self.current is not None and now - self.current.t0 < 60:
            self.current.add(m, now)
        for fn in list(self.followers):
            fn(m)

    def stop(self):
        if self._stop:
            self._stop()


def recorder(ctx):
    rec = getattr(ctx.session, "xray", None)
    if rec is None:
        bus = ctx.host.bus()
        if bus is None:
            return None
        rec = ctx.session.xray = Recorder(bus)
    return rec


# -- what a message says --------------------------------------------------------------------

def _short(sid):
    return str(sid or "").split(":")[0]


def _step(m):
    t, d = m.get("type", ""), m.get("data") or {}
    if t == "ovos.intent.matched":
        how = d.get("pipeline_id") or d.get("pipeline") or ""
        conf = d.get("confidence") or d.get("conf")
        return "intent", f"{_short(d.get('skill_id'))} → {str(d.get('intent_name') or d.get('intent_type') or '').split(':')[-1]}" \
            + (f"  ({how})" if how else "") + (f"  {float(conf):.2f}" if isinstance(conf, (int, float)) else "")
    if ":" in t and "." in t.split(":")[0] and not t.startswith(("recognizer_loop", "mycroft", "ovos.", "question:")):
        return "intent", f"{t.split(':')[0]} → {t.split(':', 1)[1]}"
    if t == "mycroft.skill.handler.start":
        return "handler", str(d.get("name", ""))
    if t.startswith("ovos.skills.fallback.") and t.endswith(".request"):
        return "fallback", t[len("ovos.skills.fallback."):-len(".request")]
    if t == "question:query.response" and d.get("answer") and not d.get("searching"):
        return "query", f"{_short(d.get('skill_id'))}: {str(d.get('answer'))[:60]}"
    if t == "question:action":
        return "query", f"{_short(d.get('skill_id'))} answers"
    if t == "complete_intent_failure":
        return "unmatched", ""
    if t == "mycroft.skill.handler.error":
        return "error", f"{d.get('name', '')}: {d.get('exception') or d.get('error') or ''}"
    if t == "speak":
        return "speak", str(d.get("utterance", ""))
    if t == "ovos.utterance.handled":
        return "handled", ""
    return None


def _verdict(turn, own=None):
    """{taker, kind, detail} – by ovos-routing-judge when it is there, else from the steps."""
    try:
        from ovos_routing_judge import Claim, judge
        claim = Claim.from_messages(turn.msgs, known_ids=None, strict_known=False)
        v = judge(claim, own_ids=set(own or []), hung=turn.end is None)
        return {"kind": v.kind, "taker": v.taker or "", "detail": v.detail or ""}
    except Exception:
        pass
    taker = ""
    # common query's offers ("query" with a colon) come before the answer it chose: they took nothing
    for _, kind, line in turn.steps:
        if kind == "intent" or (kind == "query" and line.endswith(" answers")):
            taker = line.split(" ")[0]
            break
    if any(k == "unmatched" for _, k, _ in turn.steps):
        kind = "unhandled"
    elif not taker:
        kind = "hang" if turn.end is None else "unhandled"
    else:
        kind = "hit" if own and _short(taker) in {_short(o) for o in own} else "other"
    return {"kind": kind, "taker": taker, "detail": ""}


# -- showing it -------------------------------------------------------------------------------

ICON = {"intent": "🎯", "handler": "▶", "fallback": "↪", "query": "📥", "unmatched": "✗", "error": "✗",
        "speak": "🗣", "handled": "✓"}


def show(ctx, turn):
    t = ctx.t
    a, g, r, d, o = (style.ACCENT, style.OK, style.BAD, style.DIM, style.OFF) if ctx.tty else ("",) * 5
    lines = [f"{a}💬 “{turn.text}”{o}" + (f"  {d}{turn.lang}{o}" if turn.lang else "")]
    for at, kind, line in turn.steps:
        colour = r if kind in ("unmatched", "error") else g if kind in ("intent", "handled") else ""
        text = {"unmatched": t("xray.unmatched"), "handled": t("xray.handled")}.get(kind, line)
        if kind == "speak":
            text = f"“{line}”"
        lines.append(f"   {d}{at:5.2f}s{o}  {ICON.get(kind, '·')} {colour}{text}{o}")
    v = _verdict(turn)
    total = (turn.end or (turn.t0 + (turn.steps[-1][0] if turn.steps else 0))) - turn.t0
    who = {"unhandled": t("xray.nobody"), "hang": t("xray.no_answer")}.get(v["kind"]) or t("xray.taken_by", skill=v["taker"])
    lines.append(f"   {d}→{o} {who}  {d}· {total:.2f}s{o}")
    return "\n".join(lines) + "\n"


def one_line(turn):
    v = _verdict(turn)
    return f"{turn.text}\t{v['taker'] or '—'}\t{v['kind']}\t{((turn.end or time.time()) - turn.t0):.2f}s"


# -- asking -----------------------------------------------------------------------------------

class _Ask(Stream):
    """Say the sentences one by one, wait for each to end, then show it (or a line each)."""

    def __init__(self, ctx, rec, sentences, done):
        self.ctx, self.rec, self.todo, self.done = ctx, rec, list(sentences), done
        self.turns, self.turn, self._tick = [], None, None

    def start(self, emit):
        self.emit = emit
        self._tick = self.ctx.host.every(0.25, self.tick)
        self.next()

    def next(self):
        if not self.todo:
            return self.finish()
        text = self.todo.pop(0)
        self.sent = time.time()
        self.turn = None
        self.ctx.host.bus().send("recognizer_loop:utterance", {"utterances": [text], "lang": self.ctx.host.lang},
                                 {"source": "terminal", "destination": ["skills"]})
        self.tick()

    def tick(self):
        if self.turn is None:
            cur = self.rec.current
            if cur is not None and cur.t0 >= self.sent - 0.01:
                self.turn = cur
            elif time.time() - self.sent > WAIT:
                self.emit(self.ctx.t("xray.no_answer") + "\n")
                return self.next()
            else:
                return
        if self.turn.done(time.time()):
            self.turns.append(self.turn)
            self.emit(self.done(self.turn))
            self.next()

    def finish(self):
        self.stop()
        self.ctx.session.stream_done(0)

    def stop(self):
        if self._tick:
            self._tick()
            self._tick = None


class _Follow(Stream):
    def __init__(self, ctx, rec):
        self.ctx, self.rec, self.shown, self._tick = ctx, rec, set(), None

    def start(self, emit):
        def tick():
            for turn in self.rec.turns:
                if id(turn) not in self.shown and turn.done(time.time()):
                    self.shown.add(id(turn))
                    emit(show(self.ctx, turn) + "\n")
        self.shown = {id(t) for t in self.rec.turns}
        self._tick = self.ctx.host.every(0.5, tick)

    def stop(self):
        if self._tick:
            self._tick()


def _golden(ctx, sid):
    """The rows of a skill's golden utterances in the terminal's language (or English)."""
    folder = ctx.fs.skills().get(sid)
    if not folder:
        return []
    lang = (ctx.host.lang or "en-us").lower()
    for base in (folder, os.path.dirname(folder)):
        test = os.path.join(base, "test", "end2end")
        if not os.path.isdir(test):
            continue
        names = sorted(os.listdir(test))
        pick = [n for n in names if n.lower() == f"golden_utterances_{lang}.jsonl"] or \
               [n for n in names if n.lower().startswith(f"golden_utterances_{lang[:2]}")] or \
               [n for n in names if n.lower().startswith("golden_utterances_en")]
        rows = []
        for n in pick[:1]:
            with open(os.path.join(test, n), encoding="utf-8") as f:
                for line in f:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    text = row.get("utterance") or row.get("text")
                    if text:
                        rows.append(text)
        return rows
    return []


def _complete(session, args, word):
    if not args:
        return [w for w in ("why", "test") if w.startswith(word)]
    if args[0] == "test" or (args[0] == "why" and len(args) == 2):
        return skill_ids(session, args, word)
    return []


@command("xray", group="ovos", usage='xray [-n N] [-f] [--json] ["sentence"] | why "sentence" <skill> | test [skill]',
         complete=_complete)
def xray(ctx, args):
    opts, rest = options(args, flags="fj", values="n", long={"follow": "f", "json": "j"})
    rec = recorder(ctx)
    if rec is None:
        ctx.err(ctx.t("no_bus"))
        return 1
    as_json = bool(opts.get("j"))

    def render(turn):
        if as_json:
            return json.dumps(turn.as_dict(), ensure_ascii=False) + "\n"
        return show(ctx, turn) + "\n"

    if rest[:1] == ["why"]:
        if len(rest) < 3:
            raise UsageError("why")
        sentence, own = rest[1], rest[2]

        def why(turn):
            v = _verdict(turn, own=[own])
            text = show(ctx, turn)
            key = {"hit": "xray.why_hit", "captured": "xray.why_captured", "wrong_intent": "xray.why_wrong_intent",
                   "other": "xray.why_other", "unhandled": "xray.why_unhandled", "hang": "xray.why_hang"}.get(v["kind"], "xray.why_other")
            text += "\n" + ctx.t(key, skill=own, taker=v["taker"] or "—") + (f"\n   {v['detail']}" if v["detail"] else "") + "\n"
            return text
        return _Ask(ctx, rec, [sentence], why)

    if rest[:1] == ["test"]:
        sids = rest[1:] or sorted(ctx.fs.skills())
        rows = [(sid, text) for sid in sids for text in _golden(ctx, sid)]
        if not rows:
            ctx.out(ctx.t("xray.no_golden") + "\n")
            return 1
        expected = dict((text, sid) for sid, text in rows)
        bad = []

        def check(turn):
            sid = expected.get(turn.text, "")
            v = _verdict(turn, own=[sid])
            if v["kind"] in ("hit", "captured"):
                return ""
            bad.append(turn)
            return f"✗ “{turn.text}”  {sid} → {v['taker'] or '—'} ({v['kind']})\n"

        ask = _Ask(ctx, rec, [text for _, text in rows], check)
        finish = ask.finish

        def summary():
            ask.emit(ctx.t("xray.test_summary", ok=len(rows) - len(bad), all=len(rows)) + "\n")
            finish()
        ask.finish = summary
        return ask

    if rest:
        return _Ask(ctx, rec, [" ".join(rest)], render)
    if ctx.stdin:
        lines = [l.strip() for l in ctx.stdin.splitlines() if l.strip()]
        return _Ask(ctx, rec, lines, (lambda t: json.dumps(t.as_dict(), ensure_ascii=False) + "\n") if as_json
                    else (lambda t: one_line(t) + "\n"))
    if opts.get("f"):
        return _Follow(ctx, rec)
    turns = rec.turns[-int(opts.get("n", 1)):]
    if not turns:
        ctx.out(ctx.t("xray.none") + "\n")
        return 0
    for turn in turns:
        ctx.out(render(turn))
    return 0


@command("why", group="ovos", usage='why "sentence" <skill>', complete=_complete)
def why(ctx, args):
    return xray(ctx, ["why"] + args) if args else xray(ctx, [])
