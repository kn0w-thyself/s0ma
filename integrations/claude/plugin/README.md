# s0ma for Claude Code

s0ma gives Claude a living model of the software you are building: what each
part is for, what it depends on, and why it is there. This folder is the s0ma
plugin for Claude Code. It adds thirteen named commands, three hooks, the s0ma
server, and the small launcher that installs s0ma and starts the right copy of
it for each project.

It is a Claude Code plugin only. It has a `bin/` folder, and claude.ai and
Cowork do not install a plugin that has one.

This page says everything the plugin runs, fetches, sends and writes, so you
can decide whether to install it.

## What it runs

**Three hooks**, from `hooks/hooks.json`. Each runs a shell script in the
plugin's `hooks/` folder with `sh`, which on Windows is Git Bash.

- **When a session starts**, `hooks/session-start.sh` gives Claude a short
  note on whether s0ma is set up on this machine and what it can do in this
  folder, and gives you a line only when there is something to say. With uv
  on the machine it asks the launcher's `session-hint`; without uv it reads one
  fixed sentence from `scripts/not-set-up.txt`.
- **Before each Write and Edit**, `hooks/edit-guard.sh before-edit` refuses an
  edit to a file under a s0ma project's build folder, and tells Claude to
  change the `.s0ma` source instead. Outside a s0ma project it stops at once,
  without starting uv or Python.
- **After a Write or Edit to a `.s0ma` file**, `hooks/edit-guard.sh after-edit`
  has the copy of s0ma already installed for the project run `s0ma check` on
  that one file, and hands Claude what it finds.

Each hook command begins with `echo --% >/dev/null;` and ends with
`# | out-null`. In `sh` that `echo` writes nothing and the end is a comment.
On Windows without Git Bash, Claude Code runs the line in PowerShell instead,
where `--%` turns the rest of the line into plain text for `echo` and
`| out-null` throws it away, so the hook runs as nothing instead of failing.

**The server**, from `.mcp.json`, is started by `scripts/s0ma-serve` on macOS
and Linux, and by `scripts/s0ma-serve.cmd` on Windows. When uv is on the
machine and already has a Python s0ma supports, 3.11 to 3.13, it hands over
to the launcher's `serve`. Otherwise a stand-in answers, so the server never
shows as failed: on macOS and Linux the stand-in is the end of
`scripts/s0ma-serve` itself, and on Windows it is `scripts/s0ma-stand-in.ps1`,
started in Windows PowerShell with
`-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File`. The
stand-in speaks over standard input and output only, and offers one tool that
says s0ma is not set up here yet.

When the launcher's `serve` finds no copy of s0ma installed, it answers as
s0ma's setup helper. The helper offers two tools: `s0ma_setup_status`, which
reads a few files and changes nothing, and `s0ma_install`, whose own
description tells Claude to ask you before calling it. `s0ma_install` is the
same install as
`s0ma-launch install`, described in the next section. When it ends, the helper
starts the real s0ma server, passes the session to it over standard input and
output, and tells Claude that the list of tools has changed, so s0ma's own
tools appear in the same conversation. If they do not, start a new session.

**The launcher**, `launcher/s0ma_launch.py`, is one Python file. Everything
above that starts it does so through `uv run --frozen`, with the lock file
beside it, `launcher/s0ma_launch.py.lock`, which lists no packages at all. The
hooks and the server also pass `--offline` and `--no-python-downloads`, so
starting them never fetches anything. The launcher finds uv on the path, then
where uv's own installers put it, and last as the uv that started it, which uv
names in the `UV` environment variable.

**Two commands in `bin/`**, `s0ma` and `s0ma-launch`, each with a `.cmd` twin
for Windows. Claude Code puts `bin/` on the path of the terminal Claude uses.
Both find uv and hand everything to the launcher: `s0ma` runs the copy of s0ma
that belongs to the project, and `s0ma-launch` is the launcher's own command
line. `s0ma-launch uninstall` takes s0ma off the machine again when you ask;
the next section says what it deletes.

**Thirteen skills** in `skills/`. They are instructions for Claude, and what
they run is `s0ma-launch` and `s0ma`. `/s0ma:uninstall` runs
`s0ma-launch uninstall --check` first, says what will go, asks you to keep
your settings or remove everything, and only then runs `--yes` or
`--all --yes`.

## What it fetches, and when

Nothing, until you ask. The hooks open no connection, the server opens none
on its own, and nothing is installed when the plugin is.

When you ask for s0ma to be installed or updated (`/s0ma:start`,
`/s0ma:setup` and `/s0ma:update` run `s0ma-launch install` or
`s0ma-launch update`, and the setup helper's `s0ma_install` runs the same
install as `s0ma-launch install`):

- **The launcher contacts nobody.** uv fetches s0ma at the version this
  plugin brings, the open-source packages it depends on, and pytest, which
  `s0ma test` needs, from the Python package index uv is set up to use: by
  default pypi.org, which serves its files from files.pythonhosted.org.
  Nothing looks for a newer version on its own.
- **If this machine has no Python s0ma supports** (3.11, 3.12 or 3.13), uv
  downloads one the first time `s0ma` or `s0ma-launch` runs, and s0ma's own
  environment is built on it. A newer Python is never used, even when it is
  the one installed. By uv's documentation the download comes from the
  python-build-standalone project's releases on github.com, unless uv's own
  settings name a mirror. The launcher does not choose that place, only the
  folder it is kept in (below).

`s0ma-launch pin` contacts nobody either. It writes the version you name into
the project's `.s0ma-version` file without checking that the version exists.

`/s0ma:start` installs uv when it is missing, only after you say yes, with
uv's own installer from astral.sh:

```text
curl -LsSf https://astral.sh/uv/install.sh | sh
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

astral.sh serves that script from releases.astral.sh. By uv's documentation
the installer then downloads uv from uv's releases on github.com. GitHub serves
release files from its githubusercontent.com hosts.

`/s0ma:feedback` sends a feedback report only after you have read it and
approved it, to the s0ma team's feedback service at account.kn0wthyself.ai.
The first time, it also asks that service for this machine's feedback token,
which carries nothing about you, this machine or your project. The team cannot
reply to a report from inside s0ma yet; to get an answer, open an issue at
https://github.com/kn0w-thyself/s0ma/issues, where an issue is public.

`/s0ma:studi0` starts studi0, s0ma's viewer, which serves on this machine only.
Claude checks whether one is already running at `localhost` and shows it at
`studi0.localhost`. Both names are this machine.

Nothing sends analytics, usage counts or error reports, and nothing about your
project, your files or your conversation leaves the machine except in a
feedback report you approved.

This plugin's launcher also holds code for a hosted channel at
account.kn0wthyself.ai that this release does not offer; nothing this page
describes turns it on.

## What it writes, and where

- **s0ma's own folder** in your home directory, `~/.s0ma` on macOS and Linux
  and `%USERPROFILE%\.s0ma` on Windows: the installed copies of s0ma, the files
  they were installed from, the launcher's settings and state, the update log,
  and feedback drafts and receipts. `S0MA_HOME` moves the launcher's part of
  it.
- **The Python uv downloads for s0ma**, in `python` inside s0ma's folder, or
  inside the `S0MA_HOME` folder when that is set. The plugin's scripts and the
  launcher tell uv so with uv's own `UV_PYTHON_INSTALL_DIR`, unless you set it
  yourself. It is kept there, not in uv's usual folder, because some packaged
  Windows apps redirect writes to that folder and leave uv unable to find the
  Python it just installed. uv's cache stays where uv keeps it.
- **uv**, if `/s0ma:start` installed it, wherever uv's installer puts it in
  your home folder.
- **In a project**, only when you ask: a new project folder from `/s0ma:start`
  or `/s0ma:new`, the `.s0ma` sources Claude edits for you, and what s0ma's
  own build and tools write when Claude uses them. `/s0ma:off`,
  `/s0ma:on` and `/s0ma:preferences`, and your answer to studi0's offer, write
  one small file, `.s0ma/preferences.json`. While studi0 runs, it writes
  `.s0ma/studi0/active.json`.

**What `s0ma-launch uninstall` deletes, and when.** Nothing, until you add
`--yes`. `uninstall --check` says what is there and deletes nothing, and
`--check --format json` gives the same as data. `s0ma-launch uninstall --help`
lists its fields. `uninstall --yes` deletes the installed copies of s0ma, the
files they were installed from, the Python in `python`, and the launcher's
state and update log. It keeps your settings and the feedback files.
`uninstall --all --yes` deletes those too, and s0ma's folder when nothing else
is in it. It also deletes the tool-call log s0ma's telemetry writes to
`~/.cache/s0ma-mcp/telemetry.jsonl`, when there is one, and that folder when
nothing else is in it. The log goes only as a plain file: when `.cache`,
`.cache/s0ma-mcp` or the log is a link, nothing there is deleted and the link
is named. Nothing else in `~/.cache` is touched.

It deletes only what s0ma or uv put there, one entry at a time, even inside
`toolchains`, `downloads` and `python`. Anything else is left where it is and
named, and its folder stays. A link is removed as a link, never what it points
to. It refuses, and deletes nothing, when `S0MA_HOME` points at your home
folder, a folder above it, or a folder `s0ma-launch` never wrote to.

A folder in use, as on Windows while s0ma runs, is left whole and listed in
`launcher/remove-pending`. The next time the server starts, or you run
`s0ma-launch install`, the launcher deletes what that file lists and nothing
else. A file the launcher writes again before then, such as a setting you change,
comes off that list, and a successful install or update drops the list. On
Windows the Python `s0ma-launch` itself runs on cannot be deleted while it
runs, so `uninstall` leaves it and writes `launcher/remove-python`.

The hooks write nothing, and neither does the stand-in server. The two
Windows commands, `bin/s0ma-launch.cmd` and `scripts/s0ma-serve.cmd`, delete
one thing, and only after `uninstall` asked for it: the Python it had to leave,
which goes once nothing runs on it, at the latest the next time Claude starts
s0ma. They take only the entries uv made in s0ma's `python` folder, by the
names the launcher writes to `launcher/remove-python-names` just before it
says they may, then `launcher/remove-python`, that list, and any of s0ma's
folders left empty, and nothing through a link. They run no program but uv
to do it.

## Switching it off

- **For one project:** `/s0ma:off`, or say "turn s0ma off here". `/s0ma:on`
  turns it back on.
- **Everywhere:** disable the s0ma plugin in Claude Code's `/plugin` manager.
- **Gone:** `/s0ma:uninstall`, or say "uninstall s0ma". It takes s0ma off
  this machine, then tells you the one step left: taking the plugin off with
  `/plugin`.

[Removing s0ma](https://github.com/kn0w-thyself/s0ma/blob/main/docs/uninstall.md)
has the complete uninstall steps, and
[What s0ma trusts](https://github.com/kn0w-thyself/s0ma/blob/main/docs/trust-model.md)
has every connection s0ma can make, with the test that holds each one.

## Reporting a problem

Open an issue on the
[s0ma issue tracker](https://github.com/kn0w-thyself/s0ma/issues). Issues there
are public, so leave out anything private. Or type `/s0ma:feedback` in Claude:
you read the report first, and it is sent to the s0ma team only when you
approve it. The team cannot reply to it from inside s0ma yet, so open an issue
when you want an answer.

## License

Apache License 2.0. See `LICENSE`.
