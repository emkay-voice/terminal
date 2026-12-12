"""See what's going on (terminal#8): df, free, uptime, uname, nproc, du, ps, top,
systemctl, reboot, kill.

In a browser these mean what Emkay has, not the PC's: the Host says what the
machine is (Host.device, Host.processes, Host.services), and Emkay's Host
answers with what the browser knows – its storage for Emkay, the memory
Python has, the services and skills running in the worker.
"""
import os
import time

from .. import style
from . import App, UsageError, command, options, skill_ids


def _size(n, human=True):
    if n is None:
        return "?"
    if not human:
        return str(int(n // 1024))
    for unit in ("B", "K", "M", "G", "T"):
        if abs(n) < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if unit == "B" or n >= 10 else f"{n:.1f}{unit}"
        n /= 1024


def _ago(seconds):
    seconds = int(max(0, seconds))
    d, rest = divmod(seconds, 86400)
    h, rest = divmod(rest, 3600)
    m, s = divmod(rest, 60)
    if d:
        return f"{d}d {h}h {m}m"
    if h:
        return f"{h}h {m}m"
    return f"{m}m {s}s" if m else f"{s}s"


def _bar(used, total, width=20, tty=True):
    if not total:
        return ""
    n = int(round(width * used / total))
    pct = 100 * used / total
    colour = style.BAD if pct > 90 else style.WARN if pct > 75 else style.OK
    bar = "█" * n + "·" * (width - n)
    return f"{colour}{bar}{style.OFF}" if tty else bar


@command("df", group="system", usage="df [-h]", h_flag=True)
def df(ctx, args):
    opts, _ = options(args, flags="hk")
    human = not opts.get("k")
    disks = ctx.host.device().get("storage") or []
    if not disks:
        ctx.err(ctx.t("not_here", what="df"))
        return 1
    width = max(len(x["name"]) for x in disks) + 2
    ctx.out(f"{ctx.t('df.name').ljust(width)}{ctx.t('df.size'):>8}{ctx.t('df.used'):>8}{ctx.t('df.free'):>8}{'':>6}\n")
    for x in disks:
        total, used = x.get("total") or 0, x.get("used") or 0
        pct = f"{100 * used / total:.0f}%" if total else "?"
        ctx.out(f"{x['name'].ljust(width)}{_size(total, human):>8}{_size(used, human):>8}"
                f"{_size(max(0, total - used), human):>8}{pct:>6}  {_bar(used, total, 16, ctx.tty)}\n")
        if x.get("note"):
            ctx.out(f"{'':{width}}{style.DIM if ctx.tty else ''}{x['note']}{style.OFF if ctx.tty else ''}\n")
    return 0


@command("free", group="system", usage="free [-h]", aliases=("mem",), h_flag=True)
def free(ctx, args):
    opts, _ = options(args, flags="hmk")
    human = not opts.get("k")
    mem = ctx.host.device().get("memory") or {}
    rows = [(k, v) for k, v in mem.items() if isinstance(v, dict)]
    if not rows and mem.get("total"):
        rows = [("mem", {"total": mem["total"], "used": mem["total"] - mem.get("free", 0)})]
        if mem.get("swap_total"):
            rows.append(("swap", {"total": mem["swap_total"], "used": mem["swap_total"] - mem.get("swap_free", 0)}))
    if not rows:
        ctx.err(ctx.t("not_here", what="free"))
        return 1
    width = max(len(ctx.t("mem." + k)) for k, _ in rows) + 2
    ctx.out(f"{'':{width}}{ctx.t('df.size'):>8}{ctx.t('df.used'):>8}\n")
    for key, m in rows:
        total, used = m.get("total"), m.get("used")
        ctx.out(f"{ctx.t('mem.' + key).ljust(width)}{_size(total, human):>8}{_size(used, human):>8}  "
                f"{_bar(used or 0, total or 0, 16, ctx.tty) if total and used is not None else ''}\n")
        if m.get("note"):
            ctx.out(f"{'':{width}}{style.DIM if ctx.tty else ''}{m['note']}{style.OFF if ctx.tty else ''}\n")
    return 0


@command("uptime", group="system")
def uptime(ctx, args):
    up = time.time() - ctx.host.started
    ctx.out(ctx.t("uptime", when=time.strftime("%H:%M"), up=_ago(up)) + "\n")
    return 0


@command("uname", group="system", usage="uname [-asnrvmo]")
def uname(ctx, args):
    import platform
    from .. import sysfiles
    opts, rest = options(args, flags="asnrvmo", long={"all": "a", "kernel-name": "s", "nodename": "n",
                                                       "kernel-release": "r", "machine": "m"})
    if rest:
        raise UsageError(rest[0])
    u = platform.uname()
    node = sysfiles.hostname(ctx.host) if sysfiles.here(ctx.host) else u.node
    release = (ctx.host.os_release() if hasattr(ctx.host, "os_release") else None) or {}
    other = "GNU/Linux" if u.system == "Linux" else (release.get("NAME") or u.system)
    version = (ctx.host.kernel_version() if hasattr(ctx.host, "kernel_version") else None) or u.version
    fields = {"s": u.system, "n": node, "r": u.release, "v": version, "m": u.machine, "o": other}
    want = "snrvmo" if opts.get("a") else ("".join(k for k in "snrvmo" if opts.get(k)) or "s")
    ctx.out(" ".join(fields[k] for k in want if fields[k]) + "\n")
    return 0


@command("nproc", group="system")
def nproc(ctx, args):
    ctx.out(f"{ctx.host.device().get('cores', 1)}\n")
    return 0


@command("du", group="system", usage="du [-sh] [path…]", h_flag=True)
def du(ctx, args):
    opts, paths = options(args, flags="shac")
    human = bool(opts.get("h"))
    fs = ctx.fs
    total_all = 0
    for p in paths or ["."]:
        if not fs.exists(p):
            ctx.err(ctx.t("no_such", cmd="du", path=p))
            continue
        real = fs.real(p)
        sizes = {}
        if real and os.path.isfile(real):
            sizes[p] = os.path.getsize(real)
        elif real:
            for root, dirs, files in os.walk(real, onerror=lambda e: None):
                ctx.tick()
                n = 0
                for f in files:
                    try:
                        n += os.lstat(os.path.join(root, f)).st_size
                    except OSError:
                        pass
                sizes[root] = n
            # add each folder's size to the folders above it
            for root in sorted(sizes, key=len, reverse=True):
                parent = os.path.dirname(root)
                if root != real and parent in sizes:
                    sizes[parent] += sizes[root]
        else:   # a made-up folder (the skills folder): each skill
            for name in fs.listdir(p):
                child = fs.abs(p).rstrip("/") + "/" + name
                r = fs.real(child)
                n = sum(os.lstat(os.path.join(a, f)).st_size for a, _, fl in os.walk(r) for f in fl) if r else 0
                if not opts.get("s"):
                    ctx.out(f"{_size(n, human):>8}  {child}\n")
                total_all += n
            ctx.out(f"{_size(total_all, human):>8}  {p}\n")
            continue
        top = sizes.get(real, 0) if real in sizes else sum(sizes.values())
        if not opts.get("s") and len(sizes) > 1:
            for root in sorted(sizes):
                if root == real:
                    continue
                shown = p.rstrip("/") + root[len(real):]
                ctx.out(f"{_size(sizes[root], human):>8}  {shown}\n")
        ctx.out(f"{_size(top, human):>8}  {p}\n")
        total_all += top
    if opts.get("c"):
        ctx.out(f"{_size(total_all, human):>8}  total\n")
    return 0


@command("ps", group="system", usage="ps")
def ps(ctx, args):
    rows = ctx.host.processes()
    if not rows:
        ctx.out(ctx.t("ps.none") + "\n")
        return 0
    now = time.time()
    d, o = (style.DIM, style.OFF) if ctx.tty else ("", "")
    ctx.out(f"{d}{'PID':>6}  {ctx.t('ps.up'):>9}  {ctx.t('ps.what')}{o}\n")
    for r in rows:
        up = _ago(now - r["since"]) if r.get("since") else "?"
        ctx.out(f"{str(r.get('pid', '')):>6}  {up:>9}  {r.get('name', '')}"
                f"{(d + '  ' + r['what'] + o) if r.get('what') and r['what'] != r.get('name') else ''}\n")
    return 0


@command("systemctl", group="system", usage="systemctl status [service]")
def systemctl(ctx, args):
    if not args or args[0] not in ("status", "list-units"):
        raise UsageError(args[0] if args else "status")
    want = args[1].removesuffix(".service") if len(args) > 1 else None
    rows = [s for s in ctx.host.services() if not want or s["name"] == want]
    if not rows:
        ctx.err(ctx.t("no_service", name=want) if want else ctx.t("not_here", what="systemctl"))
        return 4 if want else 1
    ok, bad, o = (style.OK, style.BAD, style.OFF) if ctx.tty else ("", "", "")
    now = time.time()
    for s in rows:
        mark = f"{ok}●{o}" if s["active"] else f"{bad}○{o}"
        state = ctx.t("svc.active") if s["active"] else ctx.t("svc.inactive")
        since = f" – {ctx.t('svc.since', ago=_ago(now - s['since']))}" if s.get("since") else ""
        ctx.out(f"{mark} {s['name'].ljust(16)} {state}{since}\n")
        if s.get("what"):
            ctx.out(f"    {style.DIM if ctx.tty else ''}{s['what']}{o}\n")
    return 0


class _Confirm(App):
    """A yes/no question; yes() runs on y."""

    def __init__(self, question, yes):
        self.question, self.yes = question, yes

    def start(self, session):
        self.s = session
        session.raw(self.question + " [y/N] ")

    def key(self, k):
        if k in ("y", "Y", "j", "J"):
            self.s.screen("y\n")
            ok = self.yes()
            return self.s.app_done(0 if ok else 1)
        self.s.screen("n\n")
        self.s.app_done(1)


@command("reboot", group="system")
def reboot(ctx, args):
    def go():
        ok = ctx.host.restart()
        if not ok:
            ctx.session.screen(ctx.t("not_here", what="reboot") + "\n")
        return ok
    return _Confirm(ctx.t("reboot.ask"), go)


@command("kill", group="system", usage="kill <skill id>", complete=skill_ids)
def kill(ctx, args):
    if not args:
        raise UsageError("skill")
    bus = ctx.host.bus()
    if bus is None:
        ctx.err(ctx.t("no_bus"))
        return 1
    skills = ctx.host.skill_dirs()
    status = 0
    for sid in args:
        if sid not in skills:
            ctx.err(ctx.t("no_skill", skill=sid))
            status = 1
            continue
        bus.send("skillmanager.deactivate", {"skill": sid})
        ctx.out(ctx.t("killed", skill=sid) + "\n")
    return status


class Top(App):
    """top: once a second until q – memory, uptime, the bus, the busiest message types."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.counts, self.total, self.last_total = {}, 0, 0
        self.rate = 0.0
        self.stops = []

    def start(self, session):
        self.s = session
        bus = self.ctx.host.bus()
        if bus:
            self.stops.append(bus.listen(self.count))
        session.raw("\x1b[?1049h\x1b[?25l")
        self.stops.append(self.ctx.host.every(1.0, self.tick))
        self.draw()

    def count(self, m):
        t = m["type"]
        self.counts[t] = self.counts.get(t, 0) + 1
        self.total += 1

    def tick(self):
        self.rate = self.total - self.last_total
        self.last_total = self.total
        self.draw()

    def draw(self):
        t, host = self.ctx.t, self.ctx.host
        dev = host.device()
        mem = dev.get("memory") or {}
        rows = [f"{style.BOLD}top{style.OFF} – {time.strftime('%H:%M:%S')}  ·  "
                f"{t('uptime_short', up=_ago(time.time() - host.started))}  ·  {host.version()}"]
        parts = [(k, v) for k, v in mem.items() if isinstance(v, dict)] or (
            [("mem", {"total": mem.get("total"), "used": (mem.get("total") or 0) - (mem.get("free") or 0)})] if mem.get("total") else [])
        for key, m in parts:
            if m.get("total") and m.get("used") is not None:
                rows.append(f"{t('mem.' + key)[:14].ljust(14)} {_bar(m['used'], m['total'], 24)} "
                            f"{_size(m['used'])} / {_size(m['total'])}")
        rows.append(f"{t('top.bus')}: {self.rate}/s  ·  {t('top.total', n=self.total)}")
        rows.append("")
        rows.append(f"{style.DIM}{t('top.busiest')}{style.OFF}")
        for kind, n in sorted(self.counts.items(), key=lambda kv: -kv[1])[: max(3, self.s.rows - len(rows) - 4)]:
            rows.append(f"{n:>7}  {kind}")
        rows.append("")
        rows.append(f"{style.DIM}{t('top.keys')}{style.OFF}")
        out = "\x1b[H\x1b[2J" + "\r\n".join(r[: self.s.cols + 30] for r in rows[: self.s.rows])
        self.s.raw(out)

    def key(self, k):
        if k in ("q", "Q", "esc", "ctrl-c"):
            for s in self.stops:
                try:
                    s()
                except Exception:
                    pass
            self.s.raw("\x1b[?25h\x1b[?1049l")
            self.s.app_done(0)
        elif k == "r":
            self.counts, self.total, self.last_total = {}, 0, 0

    def resize(self, cols, rows):
        self.draw()


@command("top", group="system")
def top(ctx, args):
    if not ctx.tty:
        ctx.err(ctx.t("not_here", what="top |"))
        return 1
    return Top(ctx)
