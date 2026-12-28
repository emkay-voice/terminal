"""OpenVoiceOS' own tools, as on raspOVOS (terminal#3).

ovos-say-to, ovos-speak, ovos-listen, ovos-config, ologs/ovos-logs,
ls-skills, ovos-commands, docs-*. Where OVOS' tool would open a websocket to
the bus, these use the bus the Host gives them – in Emkay the one in the
worker, on a real OVOS the usual one.
"""
import json
import os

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
    """Listen on the bus until done() or `seconds` have passed; on(msg, emit) gets each message."""

    def __init__(self, ctx, bus, on, seconds=None, start=None):
        self.ctx, self.bus, self.on, self.seconds, self.first = ctx, bus, on, seconds, start
        self._stops = []
        self.finished = False

    def start(self, emit):
        self.emit = emit
        self._stops.append(self.bus.listen(one_name(lambda m: None if self.finished else self.on(m, emit, self))))
        if self.seconds:
            self._stops.append(self.ctx.host.every(self.seconds, lambda: self.done()))
        if self.first:
            self.first()

    def done(self, status=0):
        if self.finished:
            return
        self.finished = True
        self.stop()
        self.ctx.session.stream_done(status)

    def stop(self):
        for s in self._stops:
            try:
                s()
            except Exception:
                pass
        self._stops = []


@command("ovos-say-to", group="ovos", usage='ovos-say-to "sentence"')
def say_to(ctx, args):
    if not args:
        raise UsageError("sentence")
    bus = _bus(ctx)
    if not bus:
        return 1
    sentence = " ".join(args)
    lang = ctx.host.lang
    a, d, o = (style.ACCENT, style.DIM, style.OFF) if ctx.tty else ("", "", "")
    # a skill may have asked something (a joke's "who's there?"): then this sentence is the answer, and what
    # comes of it is said by the skill that asked, until its handler (`answering`) is done
    answering = getattr(ctx.session, "asked", None)
    ctx.session.asked = None
    handler = answering

    def on(m, emit, w):
        nonlocal handler
        kind = m["type"]
        if kind == "speak":                     # or ovos.utterance.speak (one_name)
            emit(f"{a}»{o} {m['data'].get('utterance', '')}\n")
        elif kind.endswith(".intent_handler.start") or kind == "mycroft.skill.handler.start":
            name = m["data"].get("name") or kind.rsplit(".", 2)[0]
            handler = handler or name
            emit(f"{d}{ctx.t('handled_by', who=name)}{o}\n")
        elif kind.endswith(".get_response.waiting"):    # it asks, and waits: the prompt is yours, to answer
            emit(f"{d}{ctx.t('waits')}{o}\n")
            ctx.session.asked = handler or "?"
            w.done(0)
        elif answering and kind.endswith("handler.complete") and m["data"].get("name") in (answering, None):
            w.done(0)
        elif answering and kind == "ovos.utterance.handled":
            # taken: the skill goes on with it – or it had given up waiting, and this was a sentence of its own
            w._stops.append(ctx.host.every(10, lambda: w.done(0)))
        elif kind in ("ovos.utterance.handled", "complete_intent_failure"):
            if kind == "complete_intent_failure":
                emit(f"{d}{ctx.t('not_understood')}{o}\n")
            w.done(0)

    first = lambda: bus.send("recognizer_loop:utterance", {"utterances": [sentence], "lang": lang},
                             {"source": "terminal", "destination": ["skills"]})
    return _Watch(ctx, bus, on, seconds=60, start=first)


@command("ovos-speak", group="ovos", usage='ovos-speak "text"')
def speak(ctx, args):
    if not args:
        raise UsageError("text")
    bus = _bus(ctx)
    if not bus:
        return 1
    bus.send("speak", {"utterance": " ".join(args), "lang": ctx.host.lang})
    return 0


@command("ovos-listen", group="ovos")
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
