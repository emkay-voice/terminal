# <img src='https://raw.githubusercontent.com/emkay-voice/terminal/main/icon.png' card_color='#000000' width='50' height='50' style='vertical-align:bottom'/> Emkay Terminal

A terminal into the Emkay that's running – for those who love a shell. Navigate, read the logs, edit a skill, try it again, look at what's going on. It feels like logging into a raspOVOS, but there's nothing to install. Part of [Emkay](https://emkay.ai)'s Emkay Dev, works on any OpenVoiceOS.

> **Alpha** – the first commands are here; more come in the [issues](https://github.com/emkay-voice/terminal/issues).

```
  ╭─────────╮
  │  ◉   ◉  │    E M K A Y   T E R M I N A L
  │   ╰─╯   │    OpenVoiceOS at your fingertips
  ╰─────────╯

  ✓ Emkay 0.4 · profile full · language da-DK
  • Type help to see every command – exit or Ctrl+D closes the terminal.

emkay@app:~$ ls /opt/emkay/skills
emkay@app:~$ grep -rn "godmorgen" /opt/emkay/skills/ovos-skill-hygge.emkay-voice/locale/da-dk
emkay@app:~$ emkay diff
```

## Where it opens

- **In Emkay** – *About Emkay → Terminal*, behind the settings lock. Not on by default and not on phones: the first time, it asks to turn it on and installs itself like a skill. On a wide screen it opens beside Emkay, which stays in a phone-wide column on the right; on a narrow one it opens over the face ([the manual's chapter](https://emkay.ai/manual/15-terminal.html), [emkay#305](https://github.com/emkay-voice/emkay/issues/305)).
- **In Emkay Code** – a VS Code terminal over the dev bridge, also in vscode.dev ([code#25](https://github.com/emkay-voice/code/issues/25)).
- **On the house's page** – *About Emkay Home → Emkay Terminal* in [Emkay Home](https://github.com/emkay-voice/emkay-home), once Emkay Dev is on: the real thing, where the house's OVOS runs ([emkay-home#111](https://github.com/emkay-voice/emkay-home/issues/111)).
- **On a real machine** (Emkay Home, raspOVOS, a PC with OVOS) – `emkay-terminal` in your own terminal ([emkay-home#82](https://github.com/emkay-voice/emkay-home/issues/82)).

`python -m emkay_terminal.serve` is how the house does it: it opens a terminal for whoever asks on OVOS' bus, each in a pseudoterminal of its own, and carries the keys and the screen as bus messages (`ovos.emkay_terminal.*`). It doesn't ask who you are, so whoever puts it on the bus decides who gets in, and the bus must be the machine's own. With `--until FILE` it runs only while the file holds a time that isn't past.

`python -m emkay_terminal.web` is the other half, the window: xterm.js in the look it has in an Emkay, and a websocket to the terminal over the bus (`pip install emkay-terminal[web]`). Every place that shows Emkay Terminal in a page uses it, so the window is one – an Emkay on a device ([emkay-bootable](https://github.com/emkay-voice/emkay-bootable)) runs it on port 8091; a host with its own web server (tornado in Emkay Home) can use its `Bridge` and the files in `emkay_terminal/web/` instead. Who may open one is the host's to say: it writes a one-time token in `--tokens`, and the window brings it (`/?t=…&back=…&lang=…`).

It is the same terminal everywhere: one Python `Session` that reads keystrokes and writes a terminal stream, so any window can show it.

## Commands

`help` lists them, `help <command>` tells more.

| | |
|---|---|
| **Files** | `download` `upload` `ls` `cd` `pwd` `cat` `less` `nano` (`edit`) `find` `cp` `mv` `rm` `mkdir` `touch` |
| **git** (over GitHub's API) | `git clone github.com/owner/repo` · `git status` · `git diff` · `git pull` · `git log` · `propose` |
| **Text** | `clip` `paste` `head` `tail [-f]` `grep [-rinvc]` `wc` `diff` `echo` `sort` `uniq` `cut` `tr` `sed` `nl` `tee` `rev` `column -t` `jq` |
| **OpenVoiceOS** (as on raspOVOS) | `python` `ovos-say-to "…"` `ovos-ask "…" [--skill X] [--expect Y]` `ovos-wait-for <type>` `ovos-speak "…"` `ovos-listen` `ovos-stop` `ovos-status` `ovos-config show/get/set` `ologs [-f] [-l level] [word]` `ls-skills` `ovos-commands` `docs-community` |
| **What's going on** | `df` `free` (`mem`) `top` `ps` `uptime` `uname` `nproc` `du` `systemctl status` `reboot` `kill <skill>` |
| **Emkay** | `emkay status` · `emkay debug` · `emkay skills [load <folder>\|reload <skill>\|enable\|disable]` · `emkay diff` · `emkay reset` · `emkay export` · `pip install/uninstall/list` |
| **The bus** | `bus watch` (what was heard, which intent, what was said) · `bus listen [-d] [type…]` (raw JSON, `*` wildcards) · `bus emit <type> '{json}'` |
| **The net** | `curl [-I] [-o file]` `wget` `ping` (timed over HTTPS) `ip` (`ifconfig`) `open` `issue` `discuss` |
| **Looking around** | `tree` `stat` `file` `which` (`type`) `date` `cal` `whoami` `hostname` |
| **The terminal** | `help` (`ovos-help`, `man`) `history` `clear` `exit` `env` `export` `unset` `alias` `unalias` `sleep` `watch` `time` |
| **Just for fun** | `fortune` `cowsay` (Emkay says it) `sl` |

Pipes and redirection work between them: `cat a.dialog | grep -c hello`, `ls -1 /opt/emkay/skills > skills.txt`, `mkdir x && cd x`. History with ↑, Tab completes commands and paths, Ctrl+C stops `tail -f`.

Type a sentence that isn't a command, and the terminal offers `ovos-say-to "…"`. In a browser, `df`, `free`, `ps` and `top` show what *Emkay* has – the browser's storage for it, the memory Python has, the services and skills in its worker – not the PC's.

**In a script**, for a test or a demo, `ovos-ask` says a sentence and checks what came of it, and `ovos-wait-for` waits for a message instead of a guessed `sleep`:

```sh
ovos-status --wait 60
ovos-ask "what time is it" --skill date-time --expect "o'clock"
ovos-wait-for ovos.audio.output.ended -- ovos-speak "That was the time."
```

They end with 0 when it went as it should and 1 when not, so `&&` and `if` work, and `ovos-say-to` ends with 1 when nothing understood the sentence. Typed by hand they have short names too: `say-to` `ask` `wait-for` `speak` `listen` `stop` `status`. Use the `ovos-` names in a script you share: they are the names of OpenVoiceOS' own tools, and the new ones are [proposed there](https://github.com/OpenVoiceOS/ovos-bus-client/pull/508) with the same options.

**A skill from GitHub, changed and running, without leaving the terminal:**

```
git clone github.com/emkay-voice/ovos-skill-hello-example
cd ovos-skill-hello-example
nano ovos_skill_hello_example/locale/en-us/hello.dialog
emkay skills load .
ovos-say-to "hello"
propose
```

`propose` is the way back: it opens GitHub's own editor on the file you changed, with your version on the clipboard. You paste it and press *Propose changes* yourself, and GitHub makes the fork, the branch and the pull request. Nothing is sent from the terminal, and there is no key to make. It takes one file at a time; `propose <file> --to you:patch-1` puts the next one in the same pull request. If the file has changed on GitHub since you cloned it, it says so and stops, as what you paste is the whole file.

A browser can't speak git to github.com, so `git` here works like Emkay's *From GitHub*: GitHub's API says which commit and files, the files come from raw.githubusercontent.com, and `.emkay-git` keeps each file's git hash, so `status`, `diff` and `pull` are exact. `pip install ./folder` installs a clean clone from its commit.

`nano` colours what it shows by the kind of file: Python, JSON, YAML, Markdown, shell – and OVOS' own `.dialog` `.intent` `.voc` `.entity`, where `{slots}`, `(a|b)` and `[optional]` stand out. `nano -Y none` turns it off, `-Y python` picks one.

A JSON or YAML file – `mycroft.conf` too – is checked when you save it: if a
comma or quote is missing, nano says where in plain words, goes there and asks
before saving it anyway. **Alt+Y** shows a JSON file as YAML, which is easier to
type, and **Alt+J** shows it as JSON again; it is always saved in the file's
own format. `ovos-config check` checks every layer of mycroft.conf (or
`ovos-config check <file>`) and fails in scripts when one is broken.

Aliases are kept between sessions (`alias ll='ls -l'`), and `watch -n 5 emkay status` redraws every 5 seconds.

## Python, in the OVOS that runs

`python` opens a real Python prompt in the assistant's own process. In Emkay that is Emkay's Python, with the skills loaded. `bus`, `Message`, `config` (OVOS' settings), `skills` and `host` are ready:

```
>>> bus.send("speak", {"utterance": "Hello from Python"})
>>> config["lang"]
'da-dk'
```

`python -c "…"` and `python script.py [args]` run once, and code can be piped in too. Ctrl+D leaves the prompt.

`download <file>` sends a file to the device you sit at, and `upload [folder]` lets you choose files from it. In Emkay the browser does this. On a real machine the terminal says where the file is, or gives the `scp` line over ssh.

## Installed programs

A program a Python package installs (its console scripts) is a command once the package is installed. Try `pip install ovos-tui-client`, then `ovos-tui`. On a real machine it runs as a program of its own on the terminal's tty. In Emkay, where no programs can be started, it runs in Emkay's own Python. Its output, arguments and exit code still behave as for a program, and its `MessageBusClient()` is Emkay's bus.

A [Textual](https://textual.textualize.io/) app gets the whole window there, with keys, mouse and resizing, like `nano` and `top`.

## An almost real system

Where the machine has no /etc and /proc of its own (Emkay), the terminal writes them from what it knows. `cat /etc/os-release`, `/etc/hostname`, `/proc/meminfo`, `/proc/uptime`, `/proc/cpuinfo` and `/proc/mounts` show the same as `free`, `uptime` and `uname -a`, for Python and programs too. `/etc/mycroft/mycroft.conf` is OVOS' system layer, as on any OVOS.

- `mount` lists what is mounted. `mount -p` (or `myfolder`) mounts a folder from your computer, and `umount` takes it away again.
- `dmesg` shows how the machine started. In Emkay that's Python, the bundle and the skills, and how long each took.
- `journalctl -u ovos-core -f` shows the OVOS services' logs from `~/.local/state/mycroft`, where OVOS keeps them, by service or systemd unit.

On a real machine the real files are used, and nothing is written.

## The clipboard

`ologs -l error | clip` puts a log on the clipboard, `clip notes.txt` a file, and `paste` (or `clip -p`) writes out what is on it. `pbcopy`, `xclip` and `pbpaste` work too. On a desktop it uses `wl-copy` or `xclip`. Otherwise, and over ssh, it sends OSC 52, which most terminals understand, so a log from Emkay Home lands on the clipboard of the PC you sit at.

## From the log to an issue

```
emkay debug | issue "Timer skill never answers"
ologs -l error | discuss -c emkay-help "Wake word doesn't react"
```

- `issue [repo|skill] ["title"]` opens GitHub's *New issue* page with what you piped in as a code block. You read it and press *Submit* yourself, as yourself. Nothing is sent from the terminal, and it needs no token. Without a repo it uses the clone or skill you stand in, and otherwise emkay-voice/emkay. A skill id finds the skill's own repo.
- `discuss [-c category] ["title"]` does the same for Emkay's discussions. `-c <Tab>` completes the categories: `emkay-help`, `emkay-home-help`, `emkay-dev`, `ideas` …
- `emkay debug` gathers versions, platform, skills, your own edits and the last errors in the log. It takes out what was said to Emkay, keys, e-mails and IP addresses first (`--all` keeps what was said). `--xray` adds what happened with the last questions (`-n N`, default 5): who took each one, how, and how long it took – `emkay debug --xray | issue "It took the wrong skill"`. `--trace trace.json` saves the whole thing, every bus message, as a file to attach – cleaned the same way.
- `open <address|file>` opens a new tab, or shows the address to click where it can't.
- Too long for an address? The start goes in, and all of it goes on the clipboard.

Tab completes arguments too: `issue <Tab>` and `git clone github.com/emkay-voice/<Tab>` know emkay-voice's repos (fetched once a day from GitHub's public API), and `kill <Tab>`, `emkay skills reload <Tab>` and `ovos-commands <Tab>` know the installed skills. A command from a plugin can do the same with `complete=` in `@command`.

## Scripts from a profile, and the other way round

An Emkay started from a profile (`app.emkay.ai/?setup=…`, emkay#325) can bring
scripts: plain `.sh` files put in `~/scripts/`. The welcome names them – they
never run by themselves – and says so when they came with a link from
somewhere else than emkay.ai, so you look at them with `cat` first.

```sh
sh ~/scripts/routing.sh             # run one – again and again, edit it with nano
emkay replay -n 3 > repro.sh        # the last three questions as a script
sh repro.sh                         # … asked again, each one shown by xray
```

A script can end with `emkay debug --xray | issue "…"`, so what went wrong goes
straight into an issue – with `repro.sh` attached, whoever picks it up gets the
same run.

## What happened with that question? – xray

`xray` is the X-ray for a question, like *What happened?* in Emkay: what was
heard, which skill took it and how, what it said, and how long each step took.

```
xray                        # the last question
xray "what time is it"      # ask it, and see
xray -n 5   |   xray -f     # the last five  |  follow live
xray why "hello" my-skill   # why didn't my skill take it? (also: why "…" <skill>)
xray test my-skill          # its golden utterances – only the ones that go wrong
cat sentences.txt | xray    # one line per sentence: sentence, skill, verdict
xray --json | jq .          # for scripts
xray | issue                # straight into an issue
```

`why` and `test` use [ovos-routing-judge](https://github.com/emkay-voice/ovos-routing-judge)
when it is installed – the same judge as the routing test in Emkay.

## What is that message? – explain

`explain` says what a bus message, a component of the Emkay family or a setting
is – from the [technical manual](https://emkay.ai/technical-manual/), whose data
comes with the package, so it works without a network too.

```
explain ovos.home.get        # what it does, who sends it, who hears it, its data
explain intercom             # a component: what it is, its messages and settings
explain intercom/receive     # a setting: its label, hint, default and choices
explain 'ovos.peers.*'       # every message that fits, with what each does
explain lights               # everything with the word in it
bus listen -e                # the messages as they come, each with what it is for
```

The copy is kept up to date by a nightly workflow (`.github/workflows/family.yml`).

## A link to a log – pastebin

`emkay debug | pastebin` puts the text on [paste.gg](https://paste.gg) and gives you a link for whoever
helps you – on the clipboard too. It is cleaned first, as `issue` does, it asks before it sends
(anyone with the link can read it), and it is gone again after 7 days (`-e 1h|1d|7d|30d`).
`pastebin --list` shows yours, `pastebin --delete <link>` takes one away.

## Scripts and ~/.emkayrc

A script is the terminal's own commands, as sh has them: pipes, `>` `>>`, `&&`, `||`, `;`, `$VARIABLES`, `x=1`, `$1 … $@ $#`, `$( … )` and backticks, `$(( … ))` and `#` comments, and `if`/`elif`/`else`, `for`, `while`/`until`, `case`, functions, `break`, `continue`, `return` and `exit`. `test`/`[ … ]`, `seq`, `printf`, `read`, `expr`, `basename`, `dirname`, `shift`, `true` and `false` are there to build them with. A loop typed at the prompt goes on over more lines (`> `).

```
for f in $(seq 1 3); do
  if [ $f -eq 2 ]; then echo two; else echo "f is $f"; fi
done
greet() { echo "hi $1"; }; greet Emkay
```

- `chmod +x hello.sh` and then `./hello.sh Emkay` runs it. A `#!` line with python runs it with `python`.
- `sh -c 'commands'` runs a line of them.
- `examples/selftest.sh` tries all of it and says ✓ or ✗ for each: `wget https://raw.githubusercontent.com/emkay-voice/terminal/main/examples/selftest.sh` and `sh selftest.sh`.

- `sh script.sh [arguments]` runs it on its own, so `cd`, `export` and `alias` in it don't stay. `source script.sh` (or `. script.sh`) runs it here, so they do.
- `~/.emkayrc` runs when the terminal opens, like `.bashrc`. It's a good place for aliases, `export` or a `fortune`. `emkay-terminal --norc` skips it.
- On a real machine a script that starts with `#!/usr/bin/env emkay-terminal` can be run directly: `./hello.sh Emkay`.

```
# ~/.emkayrc
alias ll='ls -l'
alias skills='ls /opt/emkay/skills'
fortune
```

**Autostart:** `autostart on` runs `~/.emkay/autostart.sh` every time the assistant starts. It is never on by default. `autostart edit` writes the script, `autostart run` tries it now, and what it writes goes to the log (`ologs autostart`). On a real machine a small systemd user service runs it after `ovos.service`.

## Commands from your own package

A skill or plugin can bring its own commands: point an entry point in the `emkay.terminal.command` group at a function `(ctx, args) -> int`. Its first doc line shows in `help` under *From plugins*. It is there as soon as `pip install` is done.

```toml
[project.entry-points."emkay.terminal.command"]
weather-debug = "my_skill.terminal:weather_debug"
```

```python
def weather_debug(ctx, args):
    """show what the weather skill last fetched"""
    ctx.out("…\n")
    return 0
```

`ctx.out()` writes (down a pipe too), `ctx.err()` writes to the screen, `ctx.fs` is the terminal's files, `ctx.host.bus()` the bus. A command that fails to load never stops the terminal. To use the terminal's own helpers – its words in 14 languages, `options()` – use `emkay_terminal.commands.command` instead.

Coming: *My folder* in Emkay ([#7](https://github.com/emkay-voice/terminal/issues/7)).

## The folders

The same as on a real OpenVoiceOS, so OVOS' docs and the raspOVOS guides fit: `~/.config/mycroft/mycroft.conf`, `~/.local/share/mycroft`, `~/.local/state/mycroft`. Plus one made-up folder:

- `/opt/emkay/skills/<skill id>` – the folder each installed skill lives in, so you don't need to know where site-packages is.

## Your changes survive updates

Edit a file inside an installed skill, and the terminal keeps the edit in a layer of its own (`~/.local/share/emkay-terminal`): the original, your version, and the package's version.

- At start, Emkay lays your edits back before the skills load.
- Where a package can't be written – in Emkay the skills that come with the site are read from a read-only bundle – the first edit copies the package's folder into the overlay, and Python imports the copy from then on. Elsewhere the file is edited in place.
- When the skill gets a new version, your edit is **not** laid over it: nothing breaks, and the welcome says an edit waits.
- `emkay diff [skill|file]` shows your edits, `emkay reset [skill|file]` takes them away, `emkay export <skill>` saves the skill with your edits as a zip in `~/export`.

A file of an installed package can be edited, not moved or removed.

## Languages

Command names are English, as in Linux and OpenVoiceOS. What the terminal says – the welcome, help and errors – is in every Emkay language: Catalan, Danish, German, English, Spanish, Basque, French, Galician, Italian, Norwegian Bokmål, Dutch, Portuguese, Brazilian Portuguese and Swedish (`emkay_terminal/locale/`).

## Using it in your own window

```python
from emkay_terminal import Session

session = Session(write=send_to_the_terminal, cols=100, rows=30)
session.start()                 # the welcome and the first prompt
session.feed(keys_from_the_terminal)
session.resize(120, 40)
```

`write` gets text with ANSI codes and `\r\n`, ready for xterm.js or a pty. What the terminal runs on is a `Host` (`emkay_terminal/host.py`): the base class answers for the OVOS on the machine, and Emkay's worker gives it its own.

## Category

**Productivity**

## Tags

#terminal #shell #cli #developer #pyodide #emkay

## Questions and ideas

Ask, share an idea or show what you made in [Emkay Dev](https://github.com/orgs/emkay-voice/discussions/categories/emkay-dev) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/terminal/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.
