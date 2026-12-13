# Removing s0ma

This page takes s0ma off your machine completely: the installed software, the
small amount of state it keeps, and every place it registered itself. s0ma can
have arrived more than one way: installed from PyPI, as a project's package
or as a tool of its own with `uv tool install`, built from a clone of the
repository, or through the Claude plugin or extension. The line the quick
start has you paste into Claude is the `uv tool install` route. The steps below cover all of them. Take the ones that apply to you; the
first thing each step says is how to tell.

Three things worth knowing before you start.

**Nothing on this page contacts anyone.** Removal is deleting files and running
a package-manager command. There is nothing to close as part of removing s0ma,
and no farewell message is sent anywhere. Every request s0ma can make is listed,
one row each, in
[what s0ma trusts](trust-model.md#every-connection-s0ma-can-make).

**If you have feedback, send it first.** Type `/s0ma:feedback` in Claude, or
run `uv run s0ma feedback` in a terminal: you read the report, and it is sent
only when you say yes. Once this machine's feedback files are deleted, the
reports it sent can no longer be listed or deleted from it. The s0ma team
cannot reply to a report from inside s0ma, so if you want an answer, open
an issue at https://github.com/kn0w-thyself/s0ma/issues instead or as well,
where an issue is public. An issue needs nothing from this machine.

**Your own work is never touched by any step here.** The one thing to be careful
about is a name collision explained in [step 5](#5-remove-what-s0ma-left-in-a-project):
a *directory* called `.s0ma/` is s0ma's own scratch state and is safe to delete,
while *files* ending in `.s0ma` are the source you wrote and are not.

---

## At a glance

| Step | What it removes | Skip it if |
|---|---|---|
| [1](#1-stop-anything-that-is-still-running) | Running viewer and server processes | Nothing s0ma-related is running |
| [2](#2-take-s0ma-out-of-claude) | The Claude Code plugin, or the Claude Desktop extension | You never installed either |
| [3](#3-take-the-s0ma-server-out-of-any-other-coding-agent) | The s0ma server's registration in some other agent | You never registered it |
| [4](#4-remove-the-installed-software) | The s0ma packages installed into a project, an environment, or as a uv tool | s0ma only ever arrived through the Claude plugin or extension |
| [5](#5-remove-what-s0ma-left-in-a-project) | Scratch state, generated code, and the project's own s0ma settings | You deleted the whole project in step 4 |
| [6](#6-remove-the-folder-in-your-home-directory) | The toolchain, your settings, and feedback drafts | You want to keep your settings |

Steps 1 to 4 take s0ma off. Steps 5 and 6 are tidying, and both are optional if
you are simply putting s0ma aside for a while — except for one part of step 5,
which changes a project rather than your machine, and says so where it comes up.

---

## 1. Stop anything that is still running

Two s0ma things can be running, and neither survives a reboot, so this step is
about not fighting a live process while you delete its files.

**studi0, the visual viewer.** If you started it with `s0ma studi0`, it is
serving a page in a terminal and blocking that terminal. Press **Ctrl-C** there.
On its way out it removes the small marker file it wrote into the project
(`.s0ma/studi0/active.json`). If studi0 was killed rather than interrupted, that
marker can be left behind; it is harmless, and step 5 removes it with everything
else. Started with `--sample`, it wrote nothing in your project: it removes its
temporary folder on its way out, and one killed instead can leave a
`s0ma-sample-` folder in your system's temporary folder, which you can delete.

**The authoring server.** You never start `s0ma-mcp` yourself — your coding
agent starts it as a child process and stops it when the agent stops. Quitting
your agent is enough, and through Claude that also stops the small launcher
that started it. (If you ever ran `s0ma-mcp` directly and it appeared to hang:
that is correct behavior, not a fault. It is a server waiting to be spoken to.
Ctrl-C ends it.)

---

## 2. Take s0ma out of Claude

This step is for you if you added the s0ma plugin to Claude Code, in a terminal
or in the Code tab of the Claude Desktop app, or the s0ma extension to Claude
Desktop.

**The short way, if you have the plugin: type `/s0ma:uninstall` in Claude.** It
says what it will delete and asks you one question first: keep your settings,
or remove everything. Then it deletes, by name, what s0ma put in its folder in
your home directory, the folder of
[step 6](#6-remove-the-folder-in-your-home-directory). With "remove everything"
it also deletes your feedback files there, and the
[tool-call log](trust-model.md#the-one-record-you-can-switch-on-and-what-it-holds)
s0ma's server keeps in `~/.cache/s0ma-mcp` if you switched it on. Among the
feedback files is this machine's feedback token, so after that the reports this
machine sent can no longer be listed or deleted from it. Your projects
and your `.s0ma` files are not touched. It ends by telling you the one step it
leaves to you: taking the plugin itself off, as below.

The command it runs is `s0ma-launch uninstall`. With `--check` it says what is
there and deletes nothing, `--yes` removes the software and keeps your
settings, and `--all --yes` removes everything.

The plugin and the extension are both **wrappers**. The plugin is a little
configuration, thirteen named commands, a start-up notice and a copy of the
small program that starts s0ma. The extension is a little configuration and a
copy of that same program. Neither holds the s0ma toolchain itself: that lives
in one folder in your home directory, and
[step 6](#6-remove-the-folder-in-your-home-directory) is where it goes, unless
`/s0ma:uninstall` already took it. Removing the wrapper alone is enough to stop
s0ma doing anything at all.

**The Claude Code plugin.** Remove it the way you added it, with Claude's own
uninstall:

```text
/plugin
```

Find s0ma under installed plugins and uninstall it. In a terminal, the same
thing is `claude plugin uninstall s0ma@kn0wthyself`.

`/plugin` is for Claude Code in a terminal. If you loaded the plugin in the
Code tab of the Claude Desktop app, remove the two entries you added to your
Claude user settings file to load s0ma (`~/.claude/settings.json` on macOS and
Linux, `%USERPROFILE%\.claude\settings.json` on Windows), then close the app
and open it again.

The plugin has no settings of its own. What you saved for s0ma is in s0ma's
own folder, and [step 6](#6-remove-the-folder-in-your-home-directory) is where
it goes.

**The Claude Desktop extension.** Open **Settings → Extensions**, find s0ma, and
remove it there.

An extension is installed for one person, so removing it affects your own
Claude Desktop and nobody else's.

---

## 3. Take the s0ma server out of any other coding agent

Skip this if you never registered the s0ma server by hand, in Claude Code or
in any other agent.

Removing the software without removing the registration leaves your agent
trying to start a server that is no longer there. In **Claude Code**, from the
directory where you installed s0ma:

```bash
claude mcp remove s0ma
```

That is the mirror image of the `claude mcp add s0ma ...` line that registered
it. With no scope given it removes the server from wherever it was registered.
`claude mcp list` shows what is registered if you want to confirm before and
after. (The plugin in step 2 registers the server for itself and needs none of
this; this step is for a registration made by hand.)

**In any other MCP client**, the registration is an entry in that client's own
configuration — a block naming a server (usually `s0ma`) and the command that
starts it (`uv run s0ma-mcp` or `s0ma-mcp`). Delete that entry and restart the
client. Clients differ in where the configuration lives and whether they offer
a command for this; your client's documentation for *adding* a server names the
file to edit.

One thing to notice: if the server was registered **for the project**, the
registration is a file called `.mcp.json` inside the project directory.
Deleting the whole project directory in step 4 takes it with it.

---

## 4. Remove the installed software

Skip this if s0ma only ever arrived through the Claude plugin or extension:
nothing was installed into any project of yours, and step 6 is where that copy
lives. s0ma installed from the line pasted into Claude is route C below.

Otherwise, take the route that matches how s0ma got onto this machine. If you
are not sure, run `uv run s0ma doctor` in the directory you have been working
in: its `versions` block lists the s0ma packages it can see, and its `project`
line names the directory it resolved.

### A. A project you added s0ma to with `uv add`

If you ran `uv add` in a project, from PyPI or with the wheels you built from a
clone, the s0ma packages are in that project's package list and its `.venv/`.
Take them back out from inside the project:

```bash
uv remove s0ma-lang-core s0ma-lang-dsl
```

Name the packages you added: put `s0ma-lang-mcp` and `s0ma-lang-studi0` on that
line too if you added them. `uv remove` uninstalls them and takes them back out
of the project's package list. Your source files, including everything you
authored, are untouched.

**If that project was only ever for trying s0ma out**, deleting its directory
removes every trace of the installation in one move.

A copy of s0ma installed before the packages were renamed carries the
packages under their former names. If `uv remove` says a package is not a
dependency of the project, name them as `s0ma-core s0ma-dsl s0ma-mcp
s0ma-studi0` instead. The same holds for the `pip uninstall` and
`uv cache clean` lines below.

### B. A virtual environment you made yourself

If you installed the s0ma packages into a Python environment you created — with
`pip install` and the four installation files — remove them the same way:

```bash
pip uninstall s0ma-lang-studi0 s0ma-lang-mcp s0ma-lang-dsl s0ma-lang-core
```

`pip` asks you to confirm each one. The order shown removes the add-ons before
the pieces they build on, which keeps the output easy to follow.

If that environment existed *only* for s0ma, deleting the environment directory
is simpler and more complete than uninstalling package by package:

```bash
rm -rf .venv
```

### C. A tool installed with `uv tool install`

If you or Claude ran `uv tool install s0ma-lang`, as the
[quick start](quick-start.md) does, s0ma is a uv tool of its own, outside any
project. `uv tool list` shows it. Remove it with:

```bash
uv tool uninstall s0ma-lang
```

That removes the `s0ma` and `s0ma-mcp` commands and the environment uv kept
for them. Your projects are not touched, and neither is uv itself: it stays
until you remove it, as uv's own documentation describes. If you registered
the server by hand with `claude mcp add`, take that registration out too, as
[step 3](#3-take-the-s0ma-server-out-of-any-other-coding-agent) says.

### Optional: the shared download cache

`uv` keeps a machine-wide cache of everything it has ever installed, so the s0ma
installation files may still be sitting in it. This step is only about disk
space, and it is safe:

```bash
uv cache clean s0ma-lang-core s0ma-lang-dsl s0ma-lang-mcp s0ma-lang-studi0
```

Naming the four packages matters. `uv cache clean` with no names clears the
cache for **every** project on the machine — not harmful, but every other
project then re-downloads what it needs.

---

## 5. Remove what s0ma left in a project

If a project directory is gone, so is all of this, and you can skip the step.
Otherwise this step has two halves, and they are not alike: the first removes
things s0ma made and can make again, and the second changes the project itself.

### Generated output and scratch state — yours to delete

Any directory where you ran a s0ma command may hold up to four things s0ma
made. All four are **regenerated from your authored sources** by the next
`s0ma build`, so deleting them cannot lose work.

| Name | What it holds | Safe to delete? |
|---|---|---|
| `build/` | The Python that s0ma generated from your `.s0ma` sources | Yes — it is output, never source |
| `.s0ma/` | Local scratch state: a record of the problems your last check already knew about (so it can tell you which ones are new), a small local database, the studi0 marker, and `preferences.json` if you told Claude something about this project, such as turning s0ma off here | Yes. The one thing it costs is that file's answers: this project goes back to your machine's settings |
| `.s0ma.cache/` | The cache that lets a rebuild skip unchanged files | Yes |
| `__s0ma_cache__/` | The same cache under an older name; only in projects that predate the rename | Yes |

```bash
rm -rf build .s0ma .s0ma.cache __s0ma_cache__
```

**One name, two very different things.** `.s0ma` on its own is a *directory* —
s0ma's scratch state, and what the command above removes. A *file* whose name
ends in `.s0ma` (`src/core/core_domain.s0ma` and its siblings) is source **you
wrote**. The command above leaves every one of those alone, because it names a
directory and not a pattern; keep them if you want your authored work after
s0ma is gone.

If your project's package file sets a different build directory
(`[tool.s0ma].build_dir`), substitute that name for `build` above.

One more, only if you kept the project: the scaffolder wrote the
`/s0ma-feedback` shortcut for Claude Code into
`.claude/skills/s0ma-feedback/SKILL.md`, and the entry the Claude Desktop app
reads to open studi0 beside the chat into `.claude/launch.json`. They sit with
your project's other agent files and do nothing once the software is gone, so
remove them too:

```bash
rm -rf .claude/skills/s0ma-feedback
rm .claude/launch.json
```

If `.claude/launch.json` was there before the project was made, the scaffolder
left it as it was, and it is yours to keep. If you have added entries of your
own to the file since, delete only the `studi0` entry and keep the file.

### The project's own s0ma settings — a change to the project

Two more things may be in the project, and neither is about your machine.

| Name | What it is | Before you delete it |
|---|---|---|
| `[tool.s0ma]` in `pyproject.toml` | The project's own settings for s0ma: where its sources are, how strict a check is, where the build goes, which test runner it uses | It is the project's, not yours. Deleting it does not uninstall anything; it throws away settings that somebody will have to work out again |
| `.s0ma-version` | One line naming the version of s0ma this project is held on, so everyone working on it uses the same one | The same. It exists precisely so a project does not drift between machines |

Both are usually committed, so **removing them is a change to the project and to
everyone who works on it**, not a step in cleaning up your own computer. If you
are only removing s0ma from *this* machine, leave them alone and s0ma will
simply stop being run here. If you really are taking s0ma out of the project,
that is an ordinary edit and an ordinary commit — do it deliberately, with the
same care as any other change to a shared file.

---

## 6. Remove the folder in your home directory

One folder sits outside every project:

- macOS and Linux: `~/.s0ma`
- Windows: `%USERPROFILE%\.s0ma`

It is never inside a repository, and it is where everything that is not tied to
one project lives: the toolchain s0ma installed for itself, your settings, and
the feedback function's state. What is in it depends on how s0ma arrived. A
machine where s0ma arrived through the Claude plugin or extension has the
launcher's rows. A machine
where s0ma was installed from PyPI or a clone has only the feedback rows, and
only once `s0ma feedback` has been run there.

| What is in it | What it is | What deleting it costs you |
|---|---|---|
| `launcher/config.json` | Your settings: how s0ma keeps itself current (what `s0ma-launch set update` writes), and when Claude uses s0ma and when it shows studi0 (what `s0ma-launch set use` and `s0ma-launch set studi0` write when you tell Claude) | All of them go back to their defaults: s0ma only when you ask, and studi0 offered once per project |
| `launcher/state.json` | What is installed, which version runs here, and the last thing that went wrong | Nothing you can lose |
| `launcher/update.lock` | The file two updates use so that only one of them runs | Nothing, unless an update is running as you read this |
| `toolchains/<version>/` | One private Python environment per version of s0ma, each finished with a `.complete` marker so a half-built one is never used | **The installed software itself.** Every version has to be downloaded and built again |
| `python/` | The Python uv downloaded for s0ma, on a machine that had none s0ma supports. It is kept here, not in uv's own Python folder, and only s0ma uses it | Every installed version built on it stops working until it is installed again, and uv downloads the Python again the next time s0ma runs. Nothing else on the machine used it |
| `feedback-token` | This machine's feedback token, asked for the first time a report was sent from here. It is what lets this machine list and delete the reports it sent | The reports this machine sent can no longer be listed or deleted from it. They stay with the s0ma team. The next report you send asks for a new token, which starts a new list |
| `feedback-receipts.jsonl` | One line per report you did send: its receipt id, when it went, and enough of the summary to recognise it | Your own record of what you sent from here |
| `installation_id` | The random identifier that stands in for your name on a feedback report | Nothing you can lose. A new one is made when it is next needed, so reports sent afterwards no longer look like the same machine as the ones before |
| `feedback-drafts/` | One file per report you wrote and have not sent | Anything unsent. Check first — the command is below |

**One folder, two owners, and a variable that moves only half of it.** If you
set `S0MA_HOME`, it moves the launcher's own files: the settings, the installed
versions, and the Python uv downloaded for s0ma. The feedback rows always use
your home directory. So on a machine where `S0MA_HOME` is set there are two
places to look, not one.

**Look at your drafts first** if you wrote a report you still mean to file,
because they are in here:

```bash
uv run s0ma feedback drafts
```

Then remove it. Nothing needs to be stopped first as long as step 1 was done and
Claude is closed:

```bash
rm -rf ~/.s0ma
```

On Windows PowerShell: `Remove-Item -Recurse -Force $env:USERPROFILE\.s0ma`. If
you set `S0MA_HOME`, remove that folder too — and this one, which still holds
the feedback rows.

**If you would rather keep some of it**, the table above is the menu. Deleting
`toolchains/` and `python/` reclaims nearly all the disk space and leaves your
settings and your feedback drafts in place:

```bash
rm -rf ~/.s0ma/toolchains ~/.s0ma/python
```

---

## What is not touched

None of the steps above go near:

- **Your own project files** — every `.s0ma` file you authored, every ordinary
  Python file, your tests, your notes, your git history. s0ma only ever
  generated into `build/` and its own state directories.
- **Your git repository.** Nothing here runs a git command.
- **Python, `uv`, `curl`, or your editor.** They were prerequisites, not part of
  s0ma, and other things on your machine use them. The one exception is a
  Python uv downloaded for s0ma, which is in `python/` in the folder of step 6
  and goes with it. uv itself and uv's cache stay where uv keeps them.
- **Claude itself.** Step 2 removes one plugin or one extension; step 3 removes
  one server registration. Neither touches anything else Claude holds.

## Reinstalling later

Reinstalling is the route you used before, and the one the public repository
offers is stated once, in
[Getting started §1](getting-started.md#1-create-a-real-project): clone the
repository and build from it, with the commands in the root `README.md`
"Install" section. Build into a **new, empty directory** even if you kept an
old project, and move your `.s0ma` sources across afterwards.

If s0ma arrived through the line pasted into Claude, the same line in
[the quick start](quick-start.md) installs it again. If it arrived through the
plugin or the extension, [s0ma in Claude](guides/claude-integration.md) is the
whole route.

---

## If something resisted removal

A file that will not delete, a registration that keeps coming back, a command
that fails halfway — those are worth telling us about, and they are exactly the
kind of thing that never gets reported because the person is on their way out.

If s0ma is still installed, `/s0ma:feedback` in Claude or
`uv run s0ma feedback` in a terminal sends a report once you have read it and
said yes. If it is already gone, or you want an answer, open an issue at
https://github.com/kn0w-thyself/s0ma/issues, where an issue is public. An issue
needs nothing from the machine you are clearing.

Useful to include: which step you were on, the exact command, and what it
printed back.

**See also:** [`troubleshooting.md`](troubleshooting.md) for problems while s0ma
is still installed, and [`getting-started.md` §1](getting-started.md#1-create-a-real-project)
for the route in that this page reverses.
