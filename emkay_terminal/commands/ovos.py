"""OpenVoiceOS' own tools, as on raspOVOS (terminal#3).

ovos-say-to, ovos-speak, ovos-listen, ovos-config, ologs/ovos-logs,
ls-skills, ovos-commands, docs-*. For scripts: ovos-ask, ovos-wait-for,
ovos-stop, ovos-status – the same names, options and exit codes as proposed
for ovos-bus-client (its #508), so a script runs on any OVOS. Where OVOS' tool would open a websocket to
the bus, these use the bus the Host gives them – in Emkay the one in the
worker, on a real OVOS the usual one.
"""
import json
import os
import re
import time

from .. import check, style
from . import Stream, UsageError, command, one_name, options, skill_ids

DOCS = {
    "docs-community": "https://openvoiceos.github.io/community-docs/",
    "docs-messages": "https://openvoiceos.github.io/message_spec/",
    "docs-technical": "https://openvoiceos.github.io/ovos-technical-manual/",
}


def _bus(ctx):
    bus = ctx.host.bus()
    if bus is None:
        ctx.err(ctx.t("no_bus"))
    return bus


class _Watch(Stream):
    """Listen on the bus until done() or `seconds` have passed; on(msg, emit) gets each message.
    late(emit) gives the exit status when the time was up."""

    def __init__(self, ctx, bus, on, seconds=None, start=None, late=None):
        self.ctx, self.bus, self.on, self.seconds, self.first = ctx, bus, on, seconds, start
        self.late = late
        self._stops = []
        self.finished = False

    def start(self, emit):
        self.emit = emit
        self._stops.append(self.bus.listen(one_name(lambda m: None if self.finished else self.on(m, emit, self))))
        if self.seconds:
            self._stops.append(self.ctx.host.every(self.seconds, self._time_is_up))
        if self.first:
            self.first()

    def _time_is_up(self):
        if not self.finished:
            self.done(self.late(self.emit) if self.late else 0)

    def done(self, status=0, text=""):
        if self.finished:
            return
        self.finished = True
        self.stop()
        if text:
            self.emit(text)
        self.ctx.session.stream_done(status)

    def stop(self):
        for s in self._stops:
            try:
                s()
            except Exception:
                pass
        self._stops = []


class _Answer:
    """What came of a sentence."""

    def __init__(self):
        self.said, self.who, self.understood, self.late = [], None, True, False


def _say(ctx, args, seconds, verdict, sure=lambda answer: bool(answer.said or answer.who)):
    """Say a sentence and show what comes of it. verdict(answer, emit) gives the exit status.

    On a real machine the bus' messages are handled in threads, so the last of them can
    be a moment behind the one that ends it: unless sure(answer), it waits that moment."""
    if not args:
        raise UsageError("sentence")
    bus = _bus(ctx)
    if not bus:
        return 1
    lang = ctx.host.lang
    if len(args) == 2 and " " in args[0] and re.fullmatch(r"[a-z]{2,3}-[A-Za-z]{2,4}", args[1]):
        args, lang = args[:1], args[1]          # as OVOS' own: ovos-say-to "que horas são" pt-pt
    sentence = " ".join(args)
    answer = _Answer()
    a, d, o = (style.ACCENT, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    # a skill may have asked something (a joke's "who's there?"): then this sentence is the answer, and what
    # comes of it is said by the skill that asked, until its handler (`answering`) is done
    answering = getattr(ctx.session, "asked", None)
    ctx.session.asked = None
    handler = answering

    def end(emit, w):
        if not w.finished:
            w.done(verdict(answer, emit))

    def on(m, emit, w):
        nonlocal handler
        kind = m["type"]
        if kind in ("speak", "ovos.intent.matched"):
            answer.who = m["data"].get("skill_id") or m["context"].get("skill_id") or answer.who
        if kind == "speak":                     # or ovos.utterance.speak (one_name)
            answer.said.append(m["data"].get("utterance", ""))
            emit(f"{a}»{o} {answer.said[-1]}\n")
        elif kind.endswith(".intent_handler.start") or kind == "mycroft.skill.handler.start":
            name = m["data"].get("name") or kind.rsplit(".", 2)[0]
            handler = handler or name
            emit(f"{d}{ctx.t('handled_by', who=name)}{o}\n")
        elif kind.endswith(".get_response.waiting"):    # it asks, and waits: the prompt is yours, to answer
            emit(f"{d}{ctx.t('waits')}{o}\n")
            ctx.session.asked = handler or "?"
            end(emit, w)
        elif answering and kind.endswith("handler.complete") and m["data"].get("name") in (answering, None):
            end(emit, w)
        elif answering and kind == "ovos.utterance.handled":
            # taken: the skill goes on with it – or it had given up waiting, and this was a sentence of its own
            w._stops.append(ctx.host.every(10, lambda: end(emit, w)))
        elif kind == "complete_intent_failure":
            answer.understood = False
            emit(f"{d}{ctx.t('not_understood')}{o}\n")
            end(emit, w)
        elif kind == "ovos.utterance.handled":
            if sure(answer):
                end(emit, w)
            else:
                w._stops.append(ctx.host.every(0.3, lambda: end(emit, w)))

    first = lambda: bus.send("recognizer_loop:utterance", {"utterances": [sentence], "lang": lang},
                             {"source": "terminal", "destination": ["skills"]})

    def late(emit):
        answer.late = True
        return verdict(answer, emit)
    return _Watch(ctx, bus, on, seconds=seconds, start=first, late=late)


@command("ovos-say-to", group="ovos", usage='ovos-say-to "sentence" [lang]', aliases=("say-to",))
def say_to(ctx, args):
    return _say(ctx, args, 60, lambda answer, emit: 0 if answer.understood else 1)


def _seconds(opts, default=30):
    try:
        return float(opts.get("t", default))
    except ValueError:
        raise UsageError(f"--timeout {opts['t']}")


@command("ovos-ask", group="ovos", aliases=("ask",),
         usage='ovos-ask "sentence" [lang] [--skill TEXT] [--expect TEXT] [--timeout SECONDS]')
def ask(ctx, args):
    opts, args = options(args, values="set", long={"skill": "s", "expect": "e", "timeout": "t"})
    seconds = _seconds(opts)
    skill, expect = opts.get("s", ""), opts.get("e", "")

    def right_skill(answer):
        return skill.casefold() in (answer.who or "").casefold()

    def right_words(answer):
        return not expect or any(expect.casefold() in said.casefold() for said in answer.said)

    def verdict(answer, emit):
        wrong = []
        if answer.late:
            wrong.append(ctx.t("ask.late", seconds=f"{seconds:g}"))
        if not right_skill(answer):
            wrong.append(ctx.t("ask.wrong_skill", want=skill, who=answer.who or "–"))
        if not right_words(answer):
            wrong.append(ctx.t("ask.no_words", want=expect))
        for line in wrong:
            ctx.err(style.bad(line) if ctx.session.colour else f"✗ {line}")
        return 1 if wrong or not answer.understood else 0

    return _say(ctx, args, seconds, verdict,
                sure=lambda answer: (answer.said or answer.who) and right_skill(answer) and right_words(answer))


class _Inside:
    """The session as a command inside another one sees it: when it is done, `done` is told
    and the outer one goes on."""

    def __init__(self, session, done):
        self.__dict__.update(_session=session, _done=done)

    def __getattr__(self, name):
        return getattr(self._session, name)

    def __setattr__(self, name, value):
        setattr(self._session, name, value)

    def stream_done(self, status=0):
        self._done()


@command("ovos-wait-for", group="ovos", aliases=("wait-for",),
         usage="ovos-wait-for <type> [--match TEXT] [--timeout SECONDS] [-- command …]")
def wait_for(ctx, args):
    from ovos_bus_names import legacy
    line = []
    if "--" in args:
        at = args.index("--")
        args, line = args[:at], args[at + 1:]
    opts, args = options(args, values="mt", long={"match": "m", "timeout": "t"})
    if len(args) != 1:
        raise UsageError("type")
    if line and (line[0] in ("sh", "bash", "source", ".") or "/" in line[0] or line[0] in ctx.session.functions):
        raise UsageError(line[0])       # their lines run when this one is done: it would wait for itself
    seconds = _seconds(opts)
    bus = _bus(ctx)
    if not bus:
        return 1
    want, match = legacy(args[0]), opts.get("m", "").casefold()

    found, busy = [], False

    def on(m, emit, w):
        if not found and legacy(m["type"]) == want \
                and match in json.dumps(m["data"], ensure_ascii=False).casefold():
            found.append(json.dumps(m, ensure_ascii=False) + "\n")
            if not busy:
                w.done(0, found[0])

    def late(emit):
        if found:                       # it came, but the command goes on and on
            emit(found[0])
            return 0
        ctx.err(ctx.t("ask.late", seconds=f"{seconds:g}"))
        return 1

    watch = _Watch(ctx, bus, on, seconds=seconds, late=late)

    def command_done():
        nonlocal busy
        busy = False
        if found:
            watch.done(0, found[0])

    def start():
        # what the command writes is not the message: it goes to the screen, never down the pipe
        nonlocal busy
        busy = True
        inside = type(ctx)(_Inside(ctx.session, command_done))
        result = ctx.session._call(inside, line)
        if inside.text():
            ctx.session.screen(inside.text())
        if isinstance(result, Stream):
            watch._stops.append(result.stop)
            result.start(ctx.session.screen)
        else:
            command_done()
    if line:
        watch.first = start
    return watch


@command("ovos-stop", group="ovos", aliases=("stop",))
def stop(ctx, args):
    if args:
        raise UsageError(args[0])
    bus = _bus(ctx)
    if not bus:
        return 1
    bus.send("mycroft.stop")
    return 0


@command("ovos-status", group="ovos", usage="ovos-status [service …] [--wait SECONDS]", aliases=("status",))
def status(ctx, args):
    opts, services = options(args, values="t", long={"wait": "t"})
    seconds = _seconds(opts, 0)
    services = services or ["skills", "audio", "voice"]
    bus = _bus(ctx)
    if not bus:
        return 1
    states = dict.fromkeys(services, "status.no_answer")
    began = time.monotonic()

    def query():
        for s in services:
            if states[s] != "status.ready":
                bus.send(f"mycroft.{s}.is_ready")

    def all_ready():
        return set(states.values()) == {"status.ready"}

    def show():
        rows = [(states[s] == "status.ready", f"{s}: {ctx.t(states[s])}") for s in services]
        watch.done(0 if all_ready() else 1,
                   "".join((style.ok if ok else style.bad)(text) if ctx.tty else text + "\n" for ok, text in rows))

    def on(m, emit, w):
        for s in services:
            if m["type"] == f"mycroft.{s}.is_ready.response":
                states[s] = "status.ready" if m["data"].get("status") else "status.not_ready"
        if all_ready():
            show()

    def again():        # each second: who hasn't answered, or wasn't ready
        if watch.finished:
            return
        if time.monotonic() - began >= seconds:
            show()
        else:
            query()

    watch = _Watch(ctx, bus, on, start=query)
    watch._stops.append(ctx.host.every(1, again))
    return watch


@command("ovos-speak", group="ovos", usage='ovos-speak "text"', aliases=("speak",))
def speak(ctx, args):
    if not args:
        raise UsageError("text")
    bus = _bus(ctx)
    if not bus:
        return 1
    bus.send("speak", {"utterance": " ".join(args), "lang": ctx.host.lang})
    return 0


@command("ovos-listen", group="ovos", aliases=("listen",))
def listen(ctx, args):
    bus = _bus(ctx)
    if not bus:
        return 1
    bus.send("mycroft.mic.listen")
    ctx.out(ctx.t("listening") + "\n")
    return 0


# -- ovos-config ----------------------------------------------------------------------

def _flat(d, prefix=""):
    for k, v in sorted(d.items()):
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            yield from _flat(v, key)
        else:
            yield key, v


def _user_conf_path():
    try:
        from ovos_config.locations import get_xdg_config_save_path
        return os.path.join(get_xdg_config_save_path(), "mycroft.conf")
    except Exception:
        return os.path.expanduser("~/.config/mycroft/mycroft.conf")


def _layers():
    """mycroft.conf's layers, as OpenVoiceOS reads them: default, system, user."""
    found = []
    try:
        from ovos_config import locations as L
        for name in ("DEFAULT_CONFIG", "SYSTEM_CONFIG", "OLD_USER_CONFIG", "USER_CONFIG"):
            p = getattr(L, name, None)
            if p:
                found.append(p)
    except Exception:
        pass
    found.append(_user_conf_path())
    seen = []
    for p in found:
        if p not in seen:
            seen.append(p)
    return seen


def _check(ctx, paths, layers):
    """ovos-config check: each file fine (✓) or what is wrong and where (✗)."""
    bad = checked = 0
    for p in paths:
        if not ctx.fs.exists(p):
            if not layers:
                ctx.err(ctx.t("no_such", cmd="ovos-config", path=p))
                bad += 1
            continue
        text = ctx.fs.read_text(p)
        kind = check.kind_of(p, text) or check.JSON
        found = check.problem(kind, text)
        checked += 1
        if found:
            bad += 1
            ctx.out(style.bad(ctx.t("config.broken", path=ctx.fs.show(p), why=found.say(ctx.t))))
        else:
            ctx.out(style.ok(ctx.fs.show(p)))
    if not checked and layers:
        ctx.out(ctx.t("config.none") + "\n")
    return 1 if bad else 0


@command("ovos-config", group="ovos",
         usage="ovos-config show [--section name] | get key | set key value | check [file …]",
         complete=lambda session, before, word: [w for w in ("show", "get", "set", "check")
                                                 if w.startswith(word)] if not before else [])
def config(ctx, args):
    if not args:
        args = ["show"]
    sub, rest = args[0], args[1:]
    if sub == "check":
        return _check(ctx, rest or _layers(), layers=not rest)
    if sub in ("show", "get"):
        try:
            from ovos_config import Configuration
            conf = dict(Configuration())
        except Exception:
            ctx.err(ctx.t("no_config"))
            return 1
    if sub == "show":
        opts, _ = options(rest, values="s", long={"section": "s"})
        section = opts.get("s")
        data = conf.get(section, {}) if section else conf
        if section and not isinstance(data, dict):
            data = {section: data}
        rows = list(_flat(data))
        width = min(48, max((len(k) for k, _ in rows), default=10) + 2)
        for k, v in rows:
            ctx.out(f"{k.ljust(width)}{json.dumps(v, ensure_ascii=False)}\n")
        return 0
    if sub == "get":
        if not rest:
            raise UsageError("key")
        node = conf
        for part in rest[0].split("."):
            if not isinstance(node, dict) or part not in node:
                ctx.err(ctx.t("no_key", key=rest[0]))
                return 1
            node = node[part]
        ctx.out(json.dumps(node, ensure_ascii=False, indent=2 if isinstance(node, (dict, list)) else None) + "\n")
        return 0
    if sub == "set":
        if len(rest) < 2:
            raise UsageError("key value")
        key, raw = rest[0], " ".join(rest[1:])
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        path = _user_conf_path()
        try:
            user = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        except ValueError:
            ctx.err(ctx.t("bad_conf", path=path))
            found = check.problem(check.JSON, open(path, encoding="utf-8").read())
            if found:
                ctx.err(found.say(ctx.t))
            return 1
        node = user
        parts = key.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                ctx.err(ctx.t("no_key", key=key))
                return 1
        node[parts[-1]] = value
        os.makedirs(os.path.dirname(path), exist_ok=True)
        ctx.fs.write_text(path, json.dumps(user, indent=2, ensure_ascii=False) + "\n")
        bus = ctx.host.bus()
        if bus:
            bus.send("configuration.updated")
        ctx.out(ctx.t("config_set", key=key, value=json.dumps(value, ensure_ascii=False)) + "\n")
        return 0
    raise UsageError(sub)


# -- the logs ---------------------------------------------------------------------------

class _FollowLogs(Stream):
    def __init__(self, ctx, keep):
        self.ctx, self.keep = ctx, keep
        self._stop = None

    def start(self, emit):
        self._stop = self.ctx.host.follow_logs(lambda line: emit(line + "\n") if self.keep(line) else None)

    def stop(self):
        if self._stop:
            self._stop()


@command("ologs", group="ovos", usage="ologs [-f] [-n lines] [-l level] [word]", aliases=("ovos-logs",))
def ologs(ctx, args):
    if args[:1] in (["show"], ["slice"]):     # ovos-logs show / slice: the same here
        args = args[1:]
    opts, words = options(args, flags="f", values="nl", long={"follow": "f", "lines": "n", "level": "l"})
    level = (opts.get("l") or "").upper()
    word = " ".join(words).lower()

    def keep(line):
        return (not level or f" {level} " in line or f"- {level} -" in line) and (not word or word in line.lower())
    lines = [l for l in ctx.host.logs(int(opts.get("n", 200)) * (4 if word or level else 1)) if keep(l)]
    for line in lines[-int(opts.get("n", 200)):]:
        ctx.out(_colour(ctx, line) + "\n")
    if opts.get("f"):
        first, ctx._out = ctx.text(), []
        s = _FollowLogs(ctx, keep)
        start = s.start
        s.start = lambda emit: (emit(first) if first else None, start(emit))
        return s
    return 0


def _colour(ctx, line):
    if not ctx.tty:
        return line
    for lvl, c in ((" ERROR ", style.BAD), (" WARNING ", style.WARN), ("- ERROR -", style.BAD), ("- WARNING -", style.WARN)):
        if lvl in line:
            return f"{c}{line}{style.OFF}"
    return line


# -- skills -------------------------------------------------------------------------------

def _version_of(ctx, folder):
    own = ctx.session.overlay.owner(folder) if ctx.session.overlay else None
    return own[1] if own else ""


@command("ls-skills", group="ovos")
def ls_skills(ctx, args):
    skills = ctx.host.skill_dirs()
    loaded = ctx.host.loaded_skills() if hasattr(ctx.host, "loaded_skills") else None
    # from the entry points: looking up the package of each folder took half a minute in a house
    versions = ctx.host.skill_versions() if hasattr(ctx.host, "skill_versions") else {}
    width = max((len(s) for s in skills), default=10) + 2
    ok, d, o = (style.OK, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    for sid, folder in skills.items():
        mark = "" if loaded is None else (f"{ok}●{o} " if sid in loaded else f"{d}○{o} ")
        ctx.out(f"{mark}{sid.ljust(width)}{d}{versions.get(sid) or _version_of(ctx, folder)}{o}\n")
    ctx.out(f"{d}{ctx.t('skills_count', n=len(skills))}{o}\n")
    return 0


def _examples(folder, lang):
    """A skill's examples in a language: locale/<lang>/skill.json, else skill.json."""
    lang = lang.lower()
    tries = [os.path.join(folder, "locale", lang, "skill.json"),
             os.path.join(folder, "locale", lang.split("-")[0], "skill.json"),
             os.path.join(folder, "skill.json")]
    loc = os.path.join(folder, "locale")
    if os.path.isdir(loc):
        tries[2:2] = [os.path.join(loc, d, "skill.json") for d in os.listdir(loc) if d.split("-")[0] == lang.split("-")[0]]
    for f in tries:
        try:
            data = json.load(open(f, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        return data.get("name") or "", data.get("examples") or []
    return "", []


@command("ovos-commands", group="ovos", usage="ovos-commands [skill]", complete=skill_ids)
def ovos_commands(ctx, args):
    skills = ctx.host.skill_dirs()
    if args:
        skills = {k: v for k, v in skills.items() if args[0] in k}
    a, d, o = (style.ACCENT, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    shown = 0
    for sid, folder in skills.items():
        name, examples = _examples(folder, ctx.host.lang)
        if not examples:
            continue
        shown += 1
        ctx.out(f"\n{a}{name or sid}{o} {d}{sid}{o}\n")
        for e in examples[:8]:
            ctx.out(f"  • {e}\n")
    if not shown:
        ctx.out(ctx.t("no_examples") + "\n")
    return 0


@command("docs-community", group="ovos", aliases=("docs-messages", "docs-technical"))
def docs(ctx, args):
    for name, url in DOCS.items():
        ctx.out(f"{name.ljust(16)}{url}\n")
    return 0
