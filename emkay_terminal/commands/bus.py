"""The bus (terminal#4): bus watch, bus listen, bus emit.

watch is a simplified feed, like ovos-tui-client's: what was heard, which
intent matched, what was said, which skill was busy. listen shows the raw
messages as JSON, filtered by type (wildcards allowed). emit sends one.
Ctrl+C stops watching.
"""
import fnmatch
import json
import time

from .. import family, style
from . import Stream, UsageError, command, one_name, options

#: messages too chatty to show in watch
QUIET = ("gui.", "ovos.common_play.", "mycroft.audio.service.", "ovos.phal.", "mycroft.skills.fallback",
         "enclosure.", "mycroft.mic.", "recognizer_loop:record", "ovos.utterance.cancelled")


class _Feed(Stream):
    def __init__(self, ctx, bus, line, as_is=False):
        self.ctx, self.bus, self.line, self.as_is = ctx, bus, line, as_is
        self._stop = None

    def start(self, emit):
        def on(m):
            text = self.line(m)
            if text:
                emit(text + "\n")
        self._stop = self.bus.listen(on if self.as_is else one_name(on))

    def stop(self):
        if self._stop:
            self._stop()


def _watch_line(ctx, m):
    """One message as a line for people, or None to leave it out."""
    t, d = m["type"], m["data"]
    a, ok, dim, warn, o = (style.ACCENT, style.OK, style.DIM, style.WARN, style.OFF) if ctx.tty else ("",) * 5
    stamp = f"{dim}{time.strftime('%H:%M:%S')}{o} "
    if t == "recognizer_loop:utterance":
        return stamp + f"{a}{ctx.t('bus.heard')}{o} " + " | ".join(d.get("utterances") or [])
    if t == "speak":                            # or ovos.utterance.speak: one_name
        return stamp + f"{ok}{ctx.t('bus.said')}{o} " + str(d.get("utterance", ""))
    if t.endswith(".intent_handler.start") or t.endswith(":handler.start") or t == "mycroft.skill.handler.start":
        return stamp + f"{warn}{ctx.t('bus.intent')}{o} " + str(d.get("name") or t.rsplit(".", 2)[0])
    if t == "complete_intent_failure":
        return stamp + f"{warn}{ctx.t('bus.not_understood')}{o}"
    if t == "mycroft.skill.handler.complete" or t.startswith(QUIET):
        return None
    if ":" in t and t.split(":", 1)[0].count(".") >= 1:      # skill_id:intent – an intent matched
        return stamp + f"{warn}{ctx.t('bus.intent')}{o} " + t
    return None


def _json_line(ctx, m, data_only):
    body = m["data"] if data_only else m
    text = json.dumps(body, ensure_ascii=False)
    if ctx.tty:
        return f"{style.ACCENT}{m['type']}{style.OFF} {text}" if data_only else text
    return f"{m['type']} {text}" if data_only else text


@command("bus", group="bus", usage="bus watch | listen [-d] [-e] [type …] | emit <type> ['{json}']",
         aliases=("ovos-bus",))
def bus(ctx, args):
    if not args:
        args = ["watch"]
    sub, rest = args[0], args[1:]
    b = ctx.host.bus()
    if b is None:
        ctx.err(ctx.t("no_bus"))
        return 1
    if sub == "watch":
        ctx.session.screen(f"{style.DIM if ctx.tty else ''}{ctx.t('bus.watching')}{style.OFF if ctx.tty else ''}\n")
        return _Feed(ctx, b, lambda m: _watch_line(ctx, m))
    if sub == "listen":
        opts, types = options(rest, flags="de", long={"data": "d", "explain": "e"})
        def line(m):
            if types and not any(fnmatch.fnmatch(m["type"], t) for t in types):
                return None
            text = _json_line(ctx, m, bool(opts.get("d")))
            if opts.get("e"):
                # what the message is for, from the technical manual (explain) – brought along, so offline too
                what = family.describe(m["type"])
                if what:
                    dim, o = (style.DIM, style.OFF) if ctx.tty else ("", "")
                    text += f"\n  {dim}↳ {what}{o}"
            return text
        return _Feed(ctx, b, line, as_is=True)      # the bus as it is: both names
    if sub == "emit":
        if not rest:
            raise UsageError("type")
        data = {}
        if len(rest) > 1:
            try:
                data = json.loads(" ".join(rest[1:]))
            except ValueError as e:
                ctx.err(ctx.t("bus.bad_json", why=str(e)))
                return 1
            if not isinstance(data, dict):
                ctx.err(ctx.t("bus.bad_json", why="{…}"))
                return 1
        b.send(rest[0], data)
        ctx.out(ctx.t("bus.sent", type=rest[0]) + "\n")
        return 0
    raise UsageError(sub)
