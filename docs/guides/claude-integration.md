# s0ma in Claude

s0ma gives Claude a self-model of the software you are building — an accurate,
queryable account of what each part is for, what it depends on, and why — so
answers about your project come from the project itself. Installed through
Claude it is one plugin (Claude Code, and the Code mode of the Claude Desktop
app) or one extension (the chat in the Claude Desktop app), and after that it
tells you when a newer s0ma arrives. Neither is needed to start: s0ma from PyPI
works through the `s0ma` command in Claude Code with nothing else installed.

This page is the whole route: what to install, how updates behave, how to hold
a project still, and how to take it all off again.

**The short version.**

- **s0ma from PyPI, in Claude Code and the Code mode of the Claude Desktop
  app**: paste the line in [the quick start](../quick-start.md). Claude
  installs uv and s0ma, then works through the `s0ma` command in the same
  session, with nothing else to install.
  [Without the plugin](#without-the-plugin) says what you have that way.
- **The plugin, in Claude Code and the Code mode of the Claude Desktop app**: add the
  kn0wthyself marketplace (from a checkout today, from the public catalog once
  it opens), install `s0ma@kn0wthyself`, run `/s0ma:start`. The plugin asks
  nothing at install.
- **The chat in the Claude Desktop app**: open the s0ma extension file and
  answer one setting. Claude then offers to install s0ma, and you say yes.
- **Updates** are never fetched on their own. A newer s0ma comes with a newer
  plugin or extension, the line a session begins with says so, and
  `/s0ma:update` installs it. The newer one is used from your *next* session,
  never in the middle of one, and the version you were on is kept.
- **One project on one version:** `s0ma-launch pin` holds it there,
  `s0ma-launch unpin` lets it follow along again.
- **A project that already carries its own s0ma** is never moved by any of this.

[The quick start](../quick-start.md) is the PyPI route with Claude doing the
installing: you paste one line into Claude Code, and Claude installs uv and
s0ma, then asks what you want to do.

## Which one to install

- **To start, in Claude Code**, in a terminal or an editor, and **the Code
  mode of the Claude Desktop app**: s0ma from PyPI, set up by the line in
  [the quick start](../quick-start.md). Claude works through the `s0ma`
  command, with nothing else to install.
- **For more, in the same places**: [the s0ma plugin](#install-in-claude-code).
  It adds `/s0ma:start` and the other commands, checks around each of
  Claude's edits, the s0ma server started for you, and a version held per
  project.
- **The chat in the Claude Desktop app**:
  [the s0ma extension](#install-in-claude-desktop). It brings the s0ma server.

The extension brings nothing to Code mode: no commands and no guided start. If
you use both parts of the Desktop app, install both.

## Without the plugin

s0ma installed from PyPI, with `uv tool install s0ma-lang` as the quick start
does, puts two commands on your machine, `s0ma` and `s0ma-mcp`. Claude works
through the first one.

**What you have.** Everything the `s0ma` command does: making, checking,
building and inspecting a project, and bringing existing code onto
s0ma. studi0, which `s0ma studi0` starts. The support-agent sample, walked one
step at a time with `s0ma new project --sample --step`, and the steps Claude
follows to walk you through it, which `s0ma walkthrough` prints. The same
documentation
the server serves, through `s0ma docs`.

**What you do not have.**

- No check refuses an edit under the build folder at the moment it is made.
  A hand edit there is caught at the next build instead, which stops at it.
- No `/s0ma:*` commands.
- No `s0ma-launch`, so no version held per project and no saved preferences.
- The s0ma server is not started for you.

**Connecting the server by hand.** In a terminal:

```text
claude mcp add s0ma -- s0ma-mcp
```

Then start a new session: the server's tools are there from it. Whether a
server registered this way reaches the Code tab of the Claude Desktop app has
not been checked in this release.

Never have both the plugin and a server registered by hand. The plugin starts
its own s0ma server, so both gives Claude two s0ma servers. If you add the
plugin later, first remove the one you registered: `claude mcp remove s0ma`.

**Updating and removing.**

```text
uv tool upgrade s0ma-lang      # move to the newest s0ma
uv tool uninstall s0ma-lang    # take both commands off this machine
```

Your projects are not touched by either. [Removing s0ma](../uninstall.md) is
the complete account.

## What the next release holds

**The public repository's first release does not offer this route; the next
one does.** In that release the plugin installs s0ma from the package index:
uv fetches it at the version the plugin brings. A public catalog to install it from opens once that release
has passed its first-run test. Until then, the two ways in are the ones the
first release offers, installing from PyPI and cloning the repository to build
from it, both stated once in
[Getting started §1](../getting-started.md#1-create-a-real-project), with
their commands in the root `README.md` "Install" section.

From a checkout you can try the plugin now:

- **Claude Code in a terminal** installs from a folder. Point it at the folder
  that holds `.claude-plugin/marketplace.json`; in a checkout of the s0ma repository that
  is `integrations/claude/`:

  ```text
  /plugin marketplace add <path to that folder>
  /plugin install s0ma@kn0wthyself
  ```

  Everything after this section is the same either way.

- **Claude Desktop** needs the extension built first. From a checkout:
  `scripts/pack_desktop_extension.sh`. It stages the extension outside the
  repository, and prints the two commands that pack it when the packer is not
  already installed.

### In the Code tab of the Claude Desktop app

The two `/plugin` commands above are for Claude Code in a terminal. The Code
tab of the Claude Desktop app has no `/plugin` command, so do not type them
there. Its plugin browser, in the **+** menu, lists the Anthropic and Partners
catalogs and never a plugin from a folder, and its "add marketplace" takes a
GitHub repository or an `https://` address. Claude's documentation states that
adding a marketplace from a GitHub repository on Windows needs Git for Windows.

To load the plugin from a folder in the Desktop app, add two entries to your
Claude user settings file: `~/.claude/settings.json` on macOS and Linux,
`%USERPROFILE%\.claude\settings.json` on Windows. The first names the
kn0wthyself marketplace and the folder it is in, and the second turns the
plugin on. Both are needed: with only the first, the plugin does not appear.
If the file already has either key, put the entry inside it.

On macOS and Linux:

```json
{
  "extraKnownMarketplaces": {
    "kn0wthyself": {
      "source": { "source": "directory", "path": "/path/to/s0ma/integrations/claude" }
    }
  },
  "enabledPlugins": { "s0ma@kn0wthyself": true }
}
```

On Windows, double every backslash in the path:

```json
{
  "extraKnownMarketplaces": {
    "kn0wthyself": {
      "source": { "source": "directory", "path": "C:\\path\\to\\s0ma\\integrations\\claude" }
    }
  },
  "enabledPlugins": { "s0ma@kn0wthyself": true }
}
```

Then close the Desktop app and open it again. The plugin's commands are there,
and `/s0ma:start` goes on as the rest of this page describes, with studi0
opening beside the chat.

[The plugin's own README](../../integrations/claude/plugin/README.md) says
everything it runs, fetches, sends and writes.

## What you need first

**uv.** One small program, the only thing s0ma asks of your machine: it looks
after s0ma's own Python environments. Install it from
<https://docs.astral.sh/uv/getting-started/installation/>, or with the one line
for your platform:

```text
macOS, Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh
Windows:       powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

If you install it yourself, restart Claude afterwards, so it can see the new
program. `/s0ma:start` can install it for you instead, and carries on in the
same conversation.

uv fetches s0ma from the package index it is set up to use, at the version the
plugin brings, together with the open-source packages s0ma depends on and
pytest, which `s0ma test` needs.

You do not need to install Python. If this machine has none that s0ma
supports, 3.11 to 3.13, uv downloads one the first time s0ma runs and keeps it
in s0ma's own folder. A newer Python is not used until s0ma is tested on it.

## Install in Claude Code

The plugin does not serve the chat in the Claude Desktop app, which takes
[the extension](#install-in-claude-desktop).

Step 1 names the public catalog, which opens once the next release has passed
its first-run test. Until it is open, add the marketplace from a checkout
instead, as [What the next release holds](#what-the-next-release-holds) shows;
every step after that is the same.

Steps 1 and 2 are typed in Claude Code in a terminal. In the Code tab of the
Claude Desktop app, load the plugin through your settings file instead, as
[In the Code tab of the Claude Desktop app](#in-the-code-tab-of-the-claude-desktop-app)
shows; step 3 is the same in both.

1. **Add the marketplace.** Ours needs nobody's approval and is not Anthropic's:

   ```text
   /plugin marketplace add kn0w-thyself/claude-plugins
   ```

2. **Install the plugin.**

   ```text
   /plugin install s0ma@kn0wthyself
   ```

3. **Run `/s0ma:start`.** It installs what is missing, asks what you want to
   build, builds it and shows it to you in studi0, all in one conversation.
   [Your first conversation](#your-first-conversation) below goes through it
   step by step.

`/s0ma:setup` is the detailed version of the same ground: it checks uv,
reports what is installed, offers to install s0ma if nothing is, and finishes
with `s0ma doctor`. It works entirely through the
terminal, so it still works when the s0ma server itself could not start, which
makes it the place to go when an install needs repairing.

The plugin asks nothing at install: there is no settings dialog. How s0ma
keeps itself current is a preference you change by asking Claude, and uv is
found on the path, where uv's own installers put it, or as the uv that started
the launcher.

**Before `/s0ma:start`.** A first session on a machine where s0ma is not set up
yet shows no error. Claude is told, in one line at the start of the session,
that the plugin is here but s0ma is not set up on this machine yet, so its tools
are not available, and that `/s0ma:start` sets it up. The s0ma server shows as
connected: with no uv on the machine, it is a small stand-in that offers one
tool, which says the same thing. With uv and nothing installed, the line comes
from s0ma's own launcher instead, you see it too, and the server is s0ma's own
setup helper. It reports what it can see, and it can also install s0ma when you
say yes. When that install ends, the session carries on with the real s0ma
server, and its tools appear without a restart. In Claude Code, `/s0ma:start`
is still the way in.

**On Windows**, the line a session begins with and the two checks around
Claude's edits, described [below](#around-claudes-edits), need Git for Windows,
because Claude Code runs them through Git Bash. Without it they stay silent:
nothing is said at the start of a session, and edits are neither checked nor
refused. The `s0ma` and `s0ma-launch` commands inside Claude are shell scripts
too, though each has a `.cmd` twin for a Windows shell without Git Bash. The
server starts either way.

**Where the `s0ma-launch` commands on this page run.** The plugin puts `s0ma`
and `s0ma-launch` on the path of the terminal Claude Code itself uses, so
"run `s0ma-launch status`" is something you can simply ask Claude to do. They
are not added to your own shell's path: in a terminal of your own, those
commands exist only if you put them there — from a source checkout, or from the
plugin's own folder.

### Your first conversation

`/s0ma:start` stops for you at most twice: once to install what is missing, if
anything is, and once to ask what to build. The walkthrough's demo also waits
for you between its steps. In the order you meet it:

1. **It looks at what is missing**, with `s0ma-launch status`, and asks
   nothing if nothing is.
2. **It asks one question for everything that is missing.** On a machine with
   neither uv nor s0ma, it says: "Two things are missing on this Mac: uv, a
   small tool s0ma uses to manage its own Python, and s0ma itself. Both go in
   your home folder, and nothing in your projects changes. Install them?" (on
   Windows it says "this PC", on Linux "this computer"). One yes covers all of
   it. Say no and nothing happens; `/s0ma:start` picks up again any time.
3. **It installs**, uv with uv's own installer and then s0ma with
   `s0ma-launch install`, and says what it did in one short line. There is no restart in between: the plugin's commands find uv where
   its installer put it. If a step fails, it says what was printed and hands
   over to `/s0ma:setup`.
4. **It asks what you want to build**: "One sentence is enough. Or say "show
   me" and I'll build a small sample so you can watch how it works."
5. **It creates the project and builds it** without another question, in a
   new folder inside the one the session is in, and names the folder it chose.
   For "show me", this and the next two steps are the walkthrough described
   below.
   It reports in one line what was created, how many modules and parts were
   built, and what the checks said, from what the commands printed.
6. **It shows you studi0** without asking: "It's built, and studi0 is open
   beside the chat. That's your app as a live map: every part and how they
   connect. It updates as I build." In the terminal, where there is no pane
   beside the chat, it gives you studi0's address instead.
7. **It tells you what you can say next**: what to change, how any part works,
   and two preferences you can set by saying them, "always use s0ma" and
   "always show studi0". When this conversation installed s0ma, it also tells
   you that s0ma works through Claude in this session already, that its own
   tools in Claude are there from the next session you start, and that there
   is nothing you need to do for that.

You can also begin by asking what s0ma is or how to use it. In place of the
question in step 4, Claude then takes you through the walkthrough.

The walkthrough starts with an orientation. Claude opens studi0 on a finished
example, s0ma's own sample: an app called support-agent, a customer support
agent with one guardrail, which is that it must never promise a refund to a
customer. s0ma builds the example in a temporary folder and removes it
afterward, so nothing is written in your folder. In a few sentences Claude
says what s0ma is, how you will work with it, and what you are looking at in
studi0. The page opens on a "start here" tab with two pictures of the same:
what s0ma does, and how to read the map. Then Claude asks what you want next:
a demo, a new project, or a look at an existing project.

The demo builds the same sample in a new folder, one step at a time. Claude
says what each step adds, and waits for you: say "next" to go on, or "finish"
to build the rest at once. Each step appears in studi0 as it lands. When the
last step is built and checked, it asks you to ask a question about the
sample, and answers from the project's own model, the intent and rules the
project declares, not from its code. Ask for the demo again in the same
folder and it picks up at the step the sample is on.

If you say "show me" in step 4, you have already asked for the demo, so
Claude goes through the orientation and then straight into the demo without
asking. The steps Claude follows ship inside s0ma, so they match the s0ma you
have, and `s0ma walkthrough` prints them.

s0ma's own tools in Claude arrive with your next session. Until then, Claude
works through the `s0ma` command, so nothing waits on a restart.

In a folder that is already a s0ma project, `/s0ma:start` skips straight to
building what you ask.

## Install in Claude Desktop

The extension does not serve the Code mode of the Claude Desktop app, which
takes [the plugin](#install-in-claude-code).

For its chat, Claude Desktop takes an extension file rather than a plugin. Open it, drag it
onto the Claude Desktop window, or use **Settings → Extensions → Advanced
settings → Install Extension**. Claude Desktop shows you what the extension is
and what it asks for before anything is installed.

It asks for one setting, **How s0ma keeps itself current**, which takes the
answers described under updates below. There is no uv setting here, because an
extension of this kind is started by Claude Desktop through uv itself, which is
also why you do not have to install Python for it. When this computer has no other uv, s0ma
installs with that same one.

**The first conversation installs s0ma.** No terminal is needed. In order:

1. When you ask for s0ma, Claude says s0ma is not on this computer yet and asks
   whether to install it.
2. You say yes.
3. Claude Desktop asks you to allow the tool Claude wants to use. Allow it.
4. s0ma installs into its own folder in your home directory, in a minute or
   two. Nothing in your projects changes. If it takes longer, Claude can check
   how it is going, and an install that has started finishes even if you close
   Claude.
5. s0ma's tools appear in the same conversation. If they do not, turn the s0ma
   extension off and on in Claude Desktop's Extensions settings.

Claude Desktop runs on macOS and Windows, so the extension does too. On Linux,
use Claude Code.

One difference worth knowing: an extension you were given as a file is updated
by installing the newer file. A newer extension brings a newer s0ma, and the
s0ma **toolchain** then moves exactly as described below.

## How updates work

s0ma does not update itself on its own. It asks nobody whether there is a
newer version, and fetches nothing until you ask. Each version of the plugin,
and of the Claude Desktop extension, brings its own version of s0ma, so a newer
s0ma comes with a newer plugin or extension. When it does, the line a session
begins with says so, and `/s0ma:update` (or `s0ma-launch update`) installs it
beside the one you have. The newer one is used **from your next session**.

How s0ma tells you is one preference with three answers. In Claude Code, ask
Claude to change it: it runs `s0ma-launch set update <answer>`, which saves it
on this machine. In Claude Desktop it is the extension's **How s0ma keeps
itself current** setting. The three answers, in plain words:

| Setting | What happens |
|---|---|
| `auto` | When a newer s0ma comes with a newer plugin or extension, the line a session begins with says so, and `/s0ma:update` installs it. Nothing is fetched on its own. The default. |
| `notify` | The same as `auto`. |
| `off` | s0ma never says so. You can still update by hand whenever you want. |

Four things hold whatever the setting says:

- **Nothing is fetched on its own.** The version the plugin or extension
  brings is the newest s0ma knows, and nothing is fetched until you ask.
- **Nothing changes underneath a session in progress.** An update is used from
  your next session, and the version you were on is kept.
- **It only ever moves the copy s0ma installed for itself.** A project with its
  own s0ma, a project pinned to a version, and a checkout you pointed s0ma at
  are all left exactly as they are.
- **An update can change generated files.** A newer toolchain is allowed to
  write a slightly different `build/` directory, so a project that needs its
  generated output to stay byte-for-byte stable should pin.

To do it deliberately, ask Claude for `/s0ma:update`, or run it yourself:

```text
s0ma-launch update --check     # says whether there is a newer one; installs nothing
s0ma-launch update             # move to it now
```

`update` works even when the setting is `off`: `off` governs what s0ma says on
its own, not what you may ask for.

## Holding a project on one version

```text
s0ma-launch pin <version>      # the version you want, written into .s0ma-version
s0ma-launch unpin              # follow the newest installed version again
```

`pin` writes one small file, `.s0ma-version`, in the project directory. While it
is there, no update moves that project, not even one you ask for. Commit the
file and everyone working on the project is held on the same version.

**Going back** is the same command. The previous version is always kept after an
update, so pinning it puts the project back on it. If you pin a version this
machine does not have, s0ma says so and names the command that fetches it:
`s0ma-launch install --version <the version>`.

To see what is installed and what would run here, ask for `/s0ma:doctor`, or run
`s0ma-launch status` — it reads local files only and contacts nothing.

## The plugin updates separately from s0ma itself

Two different things update on two different schedules, and neither updates the
other. The toolchain moves when you ask, as above. The plugin is Claude's to
manage — and **Claude only auto-updates Anthropic's own marketplaces.** Ours is
not one, so a new plugin arrives when you ask for it:

```text
/plugin update s0ma@kn0wthyself
```

To stop thinking about it, turn auto-update on for our marketplace once:
`/plugin` → **Marketplaces** → **kn0wthyself** → **Enable auto-update**. Claude
then checks after a session has started and asks you to reload; the session you
are in keeps the version it loaded.

These `/plugin` commands are for Claude Code in a terminal. The Code tab of the
Claude Desktop app has no `/plugin` command.

The plugin is deliberately thin: thirteen named commands, a start-up line, the
script that starts the server and the small program that starts s0ma. A newer
plugin is also how a newer s0ma reaches you: it brings that version, and
`/s0ma:update` installs it.

## When you are offline

Everything that is already on your machine works. s0ma starts the version you
have, and `s0ma-launch status` answers in full.

A deliberate `install` or `update` with no network says so plainly: uv could
not reach the package index, s0ma shows what uv said, and the copy on this
machine keeps working. Try again when the network is back. Nothing is
half-installed: a version is built beside the one in use and only takes its
place once it is complete.

## A project that carries its own s0ma

A project that lists the s0ma packages among its own dependencies, from the
package index or from wheels built from a clone, has the toolchain inside its
own environment. Those projects are pinned by construction: s0ma will not move
them, an update does not touch them, and `pin` and `unpin` both refuse with a
sentence saying why. To move one, change the s0ma packages in the project itself, the way
you would change any other dependency.

This is deliberate. Nothing that arrived through Claude reaches into a project
that already answered the question for itself.

## Around Claude's edits

Besides the line a session begins with, the plugin has two hooks, one on each
side of an edit. Both run on this machine, and neither contacts anything.

- **Before an edit, the build folder is refused.** Every file under a s0ma
  project's build folder (`build/` in a new project, or whatever
  `[tool.s0ma].build_dir` names) is generated from the `.s0ma` sources, and a
  build stops at one that was edited by hand. So when Claude's Write or Edit
  tool would change one, the edit does not happen, and Claude is told to make
  the change in the `.s0ma` source instead, then build, and to tell you so in
  one sentence. This check runs before every Write and Edit while the plugin
  is on, in any project. Outside a s0ma project it reads a file or two, finds
  no s0ma project, and lets the edit through without starting uv or Python.
- **After an edit to a `.s0ma` file, s0ma checks it.** The copy of s0ma that
  runs in the project runs `s0ma check` on that one file. If the check reports
  errors or warnings, Claude is handed what it said, so it fixes them before it
  goes on; a clean check says nothing. With no s0ma installed, nothing runs:
  this never installs or updates anything.

Neither does anything outside a s0ma project, or in a project where you turned
s0ma off. Neither writes anything. If anything goes wrong in either, the edit
goes through and nothing is said. Neither stops an edit made some other way:
by you, or by a command Claude runs in the terminal.

## Telling s0ma how you want it

You set how s0ma is used by saying so. There is nothing to configure and no
command to learn: say "always use s0ma", or "only show studi0 when I ask", and
Claude saves it and tells you, in one sentence, what changed.

Two preferences are kept for your machine:

| Preference | Answers | What it means |
|---|---|---|
| use | `asked` (the default), `always` | With `asked`, Claude uses s0ma when you ask for it, or when the folder is already a s0ma project, and leaves other work alone. With `always`, new work is built as a s0ma project without asking first. Code you already have is moved to s0ma only when you ask, either way. |
| studi0 | `offer` (the default), `always`, `asked` | With `offer`, Claude offers studi0 once in each project, after a build, and remembers your answer. With `always`, studi0 opens at the first build of each session. With `asked`, it opens only when you ask. |

Claude saves them with `s0ma-launch set use <answer>` and
`s0ma-launch set studi0 <answer>`, in the same settings file as the update
setting. Ask "what are my s0ma settings?" and Claude reads them back, from
`s0ma-launch prefs`.

At the start of each session, Claude is given a short note: what s0ma is for,
whether this folder is a s0ma project, and what your two preferences say. You
do not see it. It is worked out from local files, opens no connection, and
writes nothing; a session where all is well still shows you nothing at all.

One project can answer differently from the rest. Say "always use s0ma in
this project" and Claude writes the answer into a small file in that project,
`.s0ma/preferences.json`. Where that file says something, it holds in that
project; everywhere else your machine's answer holds. The file is yours. Claude
writes it with its own file tools when you ask, s0ma itself only ever reads
it, and it is not meant to be committed: `.s0ma/` is the folder for your own
working state in a project.

There are three ways to have less s0ma:

- **Off for one project.** Say "turn s0ma off here", or type `/s0ma:off`.
  Claude adds `"s0ma": "off"` to that project's file, and from then on it does
  not use s0ma there, does not check your edits, and does not offer studi0.
  Nothing of yours is changed or removed. Say "turn s0ma back on", or type
  `/s0ma:on`, to undo it.
- **Off everywhere, for now.** Disable the s0ma plugin in Claude's plugin
  manager. Enable it again whenever you like.
- **Gone.** Type `/s0ma:uninstall`, then take the plugin off, as
  [Taking it off again](#taking-it-off-again) below describes.

### How studi0 is shown

studi0 is s0ma's local viewer: it shows a project its own graph, from this
machine. Claude starts it with `s0ma studi0` as a command that keeps running in
the background, reads the address it prints (`http://studi0.localhost:5710/`,
or another port when that one is taken), and shows it to you. Where the session
can open a web page in a pane beside the chat, as the Claude Desktop app can,
studi0 opens there; anywhere else, Claude gives you the address as a link. If
studi0 is already running for the project, Claude uses that one. When it shows
up after a build is the studi0 preference above.

A project made with `s0ma new project` also carries `.claude/launch.json`, an
entry the Claude Desktop app reads to open studi0 beside the chat at its own
address, `http://studi0.localhost:5710`. The entry starts nothing: it reaches a
studi0 that is already running on that port, and not one that had to take
another.

## The thirteen things you can ask for by name

The plugin adds thirteen commands. Type the name, or just say what you want.

| Command | What it does |
|---|---|
| `/s0ma:start` | Start with s0ma, or learn it: says what s0ma is and how to work with it here, installs what is missing, and builds a first project or walks a small sample step by step in studi0. |
| `/s0ma:build` | How Claude works on a s0ma project: edits the `.s0ma` sources, checks, builds and tests, and shows studi0 after a build as your preference says. Claude uses it when you ask for changes to a s0ma project. |
| `/s0ma:studi0` | Starts studi0 for this project and shows it, beside the chat or as a link. Say "show me studi0". |
| `/s0ma:setup` | Gets s0ma working here: checks uv, installs the toolchain, ends with a health check. The recovery path when anything is wrong. |
| `/s0ma:new` | Starts a new s0ma project with `s0ma new project`, and proves it works. |
| `/s0ma:retrofit` | Brings an existing codebase onto s0ma one module at a time, starting from the Python in it. The long version is [Retrofitting an existing codebase](retrofit-existing-codebase.md). |
| `/s0ma:feedback` | Helps you tell the team about s0ma. Claude writes the report up and shows it to you, and it is sent only when you approve it. |
| `/s0ma:update` | Checks for a newer s0ma, moves to it, or explains pinning. |
| `/s0ma:doctor` | Works out why s0ma is not doing what it should, and says what each finding means. |
| `/s0ma:preferences` | Sets or reads how s0ma and studi0 are used, on this machine or in one project. |
| `/s0ma:off` | Turns s0ma off in this project only. |
| `/s0ma:on` | Turns it back on in this project. |
| `/s0ma:uninstall` | Takes s0ma off this machine. Says what it will delete and asks first. Your projects and your `.s0ma` files are not touched. |

Every one of them works through the terminal, so they all still work when the
s0ma server itself could not start.

## Taking it off again

Type `/s0ma:uninstall`. It says what it will delete, then asks one question:
keep your settings, or remove everything. Only after your answer does it run
`s0ma-launch uninstall`, which deletes, by name, what s0ma put on this machine:
the toolchain, everything s0ma downloaded, and the Python uv downloaded for it
if it needed one, all in one folder in your home directory, `~/.s0ma` on macOS
and Linux and `%USERPROFILE%\.s0ma` on Windows, which is never inside a
project. "Remove everything" also takes your settings and feedback files, this
machine's feedback token among them, so the reports it sent can no longer be
listed or deleted from here, and the tool-call log s0ma's server writes to `~/.cache/s0ma-mcp` when you switch
that log on. Your projects and your `.s0ma` files are not touched.

That leaves one step, and it is Claude's: the plugin is still on. Remove it
with `/plugin`, or the extension through Claude Desktop's Extensions settings;
each is Claude's own uninstall and takes the wrapper away. `/s0ma:uninstall`
says so at the end, and does not take this step for you.

`/plugin` is for Claude Code in a terminal. If you loaded the plugin in the
Code tab of the Claude Desktop app, remove the two entries you added to your
settings file, then close the app and open it again.

[Removing s0ma](../uninstall.md) is the complete account: what to stop first,
what each thing is, and what deleting it costs you.

---

Installing some other way? The route the public repository's first release
offers — the source route — is stated once in
[Getting started §1](../getting-started.md#1-create-a-real-project), with its
commands in the root `README.md` "Install" section.
If something here did not behave as described,
[Troubleshooting](../troubleshooting.md) translates what s0ma printed into what
to do about it. Telling us is the point of a beta. `/s0ma:feedback` in Claude,
or `s0ma feedback` in a terminal, writes a report up, shows it to you, and sends
it once you approve it. The team cannot reply to a report from inside s0ma,
so if you want an answer, open an issue at
https://github.com/kn0w-thyself/s0ma/issues, where an issue is public. A
[discussion](https://github.com/kn0w-thyself/s0ma/discussions) on the
repository works too.
