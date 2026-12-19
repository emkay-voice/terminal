"""explain: what a bus message, a component or a setting of the Emkay family is.

    explain ovos.home.get          what it does, who sends it, who hears it, its data
    explain ovos-skill-intercom    what it is, its version, the messages it sends and hears
    explain intercom               the same, when only one component has that in its name
    explain intercom/receive       a setting: its label, hint, default and choices
    explain 'ovos.peers.*'         every message that fits, with what each does
    explain lights                 everything with the word in its name or text

From the technical manual (emkay.ai/technical-manual), brought along in the
package – so it works without a network.
"""
import json

from .. import family, style
from . import UsageError, command, options


def _complete(session, args, word):
    if args:
        return []
    d = family.data()
    return sorted(n for n in list(d["m"]) + list(d["c"]) if n.startswith(word))[:200]


@command("explain", group="bus", complete=_complete, usage="explain <message | component | component/setting | word> [--json]")
def explain(ctx, args):
    opts, rest = options(args, flags="j", long={"json": "j"})
    if not rest:
        raise UsageError("explain")
    word = " ".join(rest)
    b, dim, a, o = (style.BOLD, style.DIM, style.ACCENT, style.OFF) if ctx.tty else ("",) * 4
    d = family.data()

    def out(line=""):
        ctx.out(line + "\n")

    def names(xs):
        return ", ".join(xs) if xs else "–"

    # a message
    name, m = family.message(word)
    if m:
        if opts.get("j"):
            out(json.dumps({"message": name, **m}, ensure_ascii=False, indent=2))
            return 0
        out(f"{b}{word}{o}" + (f"  {dim}({name}){o}" if name != word else ""))
        out("  " + (m.get("d") or f"{dim}{ctx.t('explain.no_text')}{o}"))
        out(f"  {dim}{ctx.t('explain.sent_by')}{o}  {names(m.get('s'))}")
        out(f"  {dim}{ctx.t('explain.heard_by')}{o}  {names(m.get('h'))}")
        if m.get("k"):
            out(f"  {dim}{ctx.t('explain.data')}{o}  {names(m['k'])}")
        if m.get("o"):
            out(f"  {dim}{ctx.t('explain.ovos')}{o}")
        out(f"  {a}{d.get('site', '')}{m.get('u', '')}{o}")
        return 0

    # a setting: component/key
    if "/" in word:
        comp, _, key = word.partition("/")
        comp = family.component(comp) or comp
        x = d["s"].get(f"{comp}/{key}")
        if x:
            if opts.get("j"):
                out(json.dumps({"setting": f"{comp}/{key}", **x}, ensure_ascii=False, indent=2))
                return 0
            out(f"{b}{key}{o}  {dim}{comp}{o}")
            if x.get("l"):
                out("  " + x["l"])
            if x.get("h"):
                out(f"  {dim}{x['h']}{o}")
            if x.get("t"):
                out(f"  {dim}{ctx.t('explain.type')}{o}  {x['t']}")
            if x.get("v") is not None:
                out(f"  {dim}{ctx.t('explain.default')}{o}  {json.dumps(x['v'], ensure_ascii=False)}")
            if x.get("o"):
                out(f"  {dim}{ctx.t('explain.choices')}{o}  " + ", ".join(
                    str(c.get("value", c)) if isinstance(c, dict) else str(c) for c in x["o"]))
            if x.get("w"):
                out(f"  {dim}{ctx.t('explain.stored')}{o}  {x['w']}")
            return 0

    # a component
    comp = family.component(word)
    if comp:
        c = d["c"][comp]
        sends = sorted(n for n, m in d["m"].items() if comp in m.get("s", []))
        hears = sorted(n for n, m in d["m"].items() if comp in m.get("h", []))
        sets = sorted(k.split("/", 1)[1] for k in family.settings(comp))
        if opts.get("j"):
            out(json.dumps({"component": comp, **c, "sends": sends, "hears": hears, "settings": sets},
                           ensure_ascii=False, indent=2))
            return 0
        out(f"{b}{comp}{o}  {dim}{c.get('k', '')}{' ' + c['v'] if c.get('v') else ''}{o}")
        if c.get("d"):
            out("  " + c["d"])
        for label, xs in ((ctx.t("explain.sends"), sends), (ctx.t("explain.hears"), hears),
                          (ctx.t("explain.settings"), sets)):
            if xs:
                out(f"  {dim}{label} ({len(xs)}){o}  " + ", ".join(xs[:12]) + (" …" if len(xs) > 12 else ""))
        out(f"  {a}{d.get('site', '')}c-{comp}.html{o}")
        return 0

    # a word, or a pattern
    hits = family.find(word)
    if not hits:
        ctx.err(ctx.t("explain.nothing", word=word) + "\n")
        return 1
    if opts.get("j"):
        out(json.dumps([{"kind": k, "name": n, "text": t} for k, n, t in hits], ensure_ascii=False, indent=2))
        return 0
    width = min(44, max(len(n) for _, n, _ in hits))
    kw = max(len(ctx.t("explain." + k)) for k, _, _ in hits)
    for kind, n, text in hits:
        out(f"{a}{n.ljust(width)}{o}  {dim}{ctx.t('explain.' + kind).ljust(kw)}{o}  {text[:90]}")
    out(f"{dim}{ctx.t('explain.more', word=hits[0][1])}{o}")
    return 0
