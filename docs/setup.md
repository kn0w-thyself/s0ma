# Set up s0ma in Claude: steps for the agent

This page is written for an AI coding agent, most often Claude Code. A person
pasted a line that sent you here and asked you to set s0ma up for them. Follow
the steps in order, and tell the person what each step does before you run it.
The same route, written for the person, is [the quick start](quick-start.md).

Links on this page are relative to
<https://github.com/kn0w-thyself/s0ma/blob/main/docs/>.

s0ma gives Claude a living model of the software a person is building: what
each part is for, what it depends on, and why. Setting it up puts three things
on this computer: uv, the s0ma plugin for Claude Code, and s0ma itself. You
install the first two. The plugin's `/s0ma:start` command installs the third
and walks the person through a first project.

## Rules you keep

- **Ask once, and install nothing before the yes.** The question is in step 2.
- **Never ask for a password, a token or any other secret.** Nothing on this
  page needs one, and no account is needed.
- **Change nothing inside the person's projects.** Everything here goes into
  their home folder.
- **Run the commands yourself, one step at a time.** Say what the step does,
  run it, and say what it printed.
- **If a step fails, stop.** Show the person what was printed, and look the
  message up in [Troubleshooting](troubleshooting.md). Do not try another way
  round.
- **You cannot type a slash command for the person.** Step 5 is theirs, and
  your last job is to tell them plainly what it is.

## Before you start: where are you running?

Work out which of these is true, and tell the person.

1. **You can run shell commands, and `claude --version` prints a version.**
   This is Claude Code in a terminal or in an editor. Follow every step.
2. **You can run shell commands, but there is no `claude` command.** This is
   usually the Code tab of the Claude desktop app. Follow steps 1 and 2, then
   the second form of step 3.
3. **You cannot run shell commands.** This is a chat, such as the Chat tab of
   the Claude desktop app. You cannot install anything from here, so say so
   and stop. Ask the person to paste the same line into Claude Code, or into
   the Code tab of the Claude desktop app. One exception: if this chat has a
   tool named `s0ma_install`, the person already has the s0ma extension, and
   you install s0ma by asking them and then calling that tool.
   [Install in Claude Desktop](guides/claude-integration.md#install-in-claude-desktop)
   is that route.

## Step 1: Find the operating system

Use what the session already tells you. If it does not say, run one of these:

```text
macOS, Linux:         uname -s
Windows PowerShell:   $env:OS
```

**Done when** you know whether this is macOS, Linux or Windows.

On Windows, also run `git --version`. Claude Code needs Git for Windows to add
a catalog from GitHub and to run the plugin's checks. If Git is missing, tell
the person, point them to <https://git-scm.com/download/win>, and wait until
they say it is installed.

## Step 2: Ask once, then install uv if it is missing

uv is one small program, and the only thing s0ma asks of a computer: it looks
after s0ma's own Python. Nobody has to install Python.

Check for it:

```text
uv --version
```

Then ask the person one question that covers everything you are about to
install. Name only what is missing. With uv missing, the question is:

> Two things are missing on this computer: uv, a small tool s0ma uses to manage
> its own Python, and the s0ma plugin for Claude Code. Both go in your home
> folder, and nothing in your projects changes. Install them?

With uv already there, ask about the plugin alone. A no ends the setup: say
that nothing was installed and that the same line starts it again any time.

After a yes, if uv was missing, install it with uv's own installer:

```text
macOS, Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh
Windows:       powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

That line downloads uv's official installer and runs it. A person who would
rather read it first can install uv by hand from
<https://docs.astral.sh/uv/getting-started/installation/>, and you carry on
when they say it is done.

**Done when** uv is installed. In this same session `uv` may not be on the
path yet. That is fine: the installer puts it in `~/.local/bin` on macOS and
Linux and in `%USERPROFILE%\.local\bin` on Windows, and s0ma's own commands
look there.

## Step 3: Add the kn0wthyself catalog and install the plugin

**With the `claude` command**, run these two:

```text
claude plugin marketplace add kn0w-thyself/claude-plugins
claude plugin install s0ma@kn0wthyself
```

**Without the `claude` command**, in the Code tab of the Claude desktop app,
the person does this step. Ask them to open the **+** menu, open the plugin
browser, choose to add a marketplace, enter `kn0w-thyself/claude-plugins`, and
install s0ma from it. Wait until they say it is done.

**Done when** the install reports that s0ma is installed.

**If the catalog cannot be found**, it is not open yet. Stop and tell the
person so. The plugin can still be installed from a copy of the s0ma
repository, and
[What the next release holds](guides/claude-integration.md#what-the-next-release-holds)
gives those steps. Follow them only if the person asks you to.

## Step 4: Say what was installed

Tell the person, in two or three lines, what is on their computer now and
where: uv in their home folder if you installed it, and the s0ma plugin in
Claude Code's own plugin folder. Nothing in any project has changed, and s0ma
itself is not installed yet. That is the next step, and it takes one question.

## Step 5: Hand over to the person

The plugin is loaded when a session starts, so it is not in this one. Two
things are left, and only the person can do them. Tell them exactly this:

> The s0ma plugin is installed. Two steps are left, and they are yours:
>
> 1. Start a new Claude Code session in the folder where you want your first
>    project. In a terminal, type `/exit` and then `claude`. In the Claude
>    desktop app, close the app and open it again.
> 2. Type `/s0ma:start`. It asks once before it installs s0ma itself, then
>    asks what you want to build. Say "show me" and it builds a small sample
>    one step at a time and opens studi0, a live map of the project.
>
> s0ma works through me from that first session. Its own tools in Claude are
> there from the session after that, and you do nothing to get them.

Then stop. Do not start building anything in this session.

## If something goes wrong

| Where it stopped | What to do |
|---|---|
| uv would not install | Show what the installer printed. The person can install uv by hand from <https://docs.astral.sh/uv/getting-started/installation/>, and you carry on from step 3. |
| The catalog was not found | It is not open yet. See the last paragraph of step 3. |
| The plugin would not install | Show what was printed. On Windows, check that Git for Windows is installed. |
| `/s0ma:start` is not offered in the new session | The plugin did not load, so none of its commands are there. Ask the person to check that s0ma is listed as an enabled plugin (`/plugin` in a terminal), then to restart Claude, or see [Troubleshooting](troubleshooting.md). |

[Installing and updating s0ma in Claude](guides/claude-integration.md) is the
whole route in detail: what the plugin runs, how updates behave, and how to
take it all off again. [Removing s0ma](uninstall.md) lists everything that was
put on the computer.
