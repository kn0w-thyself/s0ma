# Set up s0ma with a coding agent: steps for the agent

You can set up s0ma with a coding agent that can run shell commands. The
s0ma team has tested these steps with Anthropic's Claude Code and OpenAI's
Codex. Testing with other coding agents is under way.

A person pasted a line that sent you here and asked you to install s0ma with
uv. s0ma is published by kn0wthyself as `s0ma-lang` on PyPI. These steps
install it with uv, then walk the person through s0ma and start them on one
of three things, in this same session.

The same route, written for the person, is [the quick start](quick-start.md).
Links on this page are relative to
<https://github.com/kn0w-thyself/s0ma/blob/main/docs/>.

## Rules you keep

- **Say what each step does, run it, and say what it printed.**
- **Never ask for a password, a token or an account.** Nothing here needs one.
- **If a step fails, stop.** Show the person what was printed, and look the
  message up in [Troubleshooting](troubleshooting.md). Do not try another way
  round. See the next rule if your harness held the command back.
- **Your sandbox is not a failed step.** If your sandbox or approval prompt
  refuses or holds one of these commands, that is your harness, not a failed step.
  Codex, for example, usually runs local commands with network access off and
  writes limited to the workspace and a few other folders. Your permissions
  may differ.

  Use your harness's approval process if it has one. Ask for the access this
  command needs. If approval lets the command run, check what it printed.
  If it has not run yet, run the same command once you have approval.

  Never get round a refusal by installing somewhere else. If the person
  says no, stop. If approval is unavailable or refused, stop. Say what is
  installed, what remains to do and why you stopped.

  uv's installer, `uv tool install s0ma-lang` and `uv run` may need the
  network. uv also writes to its cache and keeps installed tools and any
  Python it downloads in the person's home folder. Later `uv run` commands
  can need that access too. `uv tool update-shell` can change the person's
  shell settings. In a project, uv may create or update `.venv` and `uv.lock`.
  s0ma keeps its build output and working files in the project. studi0 keeps
  running and listens on a local port.
- **Change nothing inside the person's existing projects.** uv and s0ma go in
  their home folder. A new project goes in a new folder.
- **Do not run `python3`, `pip` or `git` to look for them.** On a Mac that
  opens a system dialog. s0ma needs only uv, and uv brings its own Python.
- **Run a project's own Python through uv.** Code in a project, such as
  `bootstrap/main.py` in the demo, is run from the project folder as
  `uv run python bootstrap/main.py`, with its arguments after it. Never call
  `python` or `python3` yourself. A build may end with
  `verify: python bootstrap/main.py`; run that through `uv run` too.
- **Make no temporary folder.** Before you create a demo or a new project,
  check the folder this session is in. It is inside an existing project when
  it, or a folder above it, holds `.git` or a `pyproject.toml`. Look for
  them by listing folders, not by running `git`. The highest folder that
  holds one is the project. The person's home folder never counts as a
  project. If you are inside a project, do not ask where to put the new
  folder. Say that you will put it beside that project, in the project's
  parent folder, give the full path, and go ahead once the person agrees.
  If they name another place, use that. If you are not inside a project,
  use this folder as the parent. Say the full path of the folder you
  create. Quote paths that contain spaces.

## Before you start: where are you running?

**Check where your commands run.** You need a shell on the computer where
the person wants s0ma installed. Claude Code and Codex can both run commands
there.

- **You are in a cloud environment, a container or on another computer.**
  Say where you are. Ask whether the person wants s0ma there. If they want
  it on their own computer, ask them to open a local session there and paste
  the same line. Wait for their answer before you install anything.
- **You can run shell commands on the chosen computer.** Follow the steps
  below. You can do this with Claude Code in a terminal or an editor, the
  Code tab of the Claude Desktop app, Codex or another agent with a shell.
- **You cannot run shell commands.** This is a chat, such as the Chat tab of
  the Claude Desktop app. You cannot install anything from here, so say so and
  stop. Ask the person to paste the same line into a coding agent that can run
  commands: Claude Code, the Code tab of the Claude Desktop app, or Codex. One
  exception: if this chat has a tool
  named `s0ma_install`, the person already has the s0ma extension, and you
  install s0ma by asking them and then calling that tool.
  [Install in Claude Desktop](guides/claude-integration.md#install-in-claude-desktop)
  is that route.

## Consent

If the person asked you to install s0ma with uv here, that is their yes.
Tell them what you will install and where, then go ahead.

> I'll install uv if it's missing, then s0ma, in your home folder. I'll leave your existing projects alone.

Ask first only if they did not ask for an install. Their yes does not
replace an approval your harness requires.

## Step 1: uv

Check for it:

```text
uv --version
```

If it is missing, install it with uv's own installer. Use the instructions
for the shell you are running. In WSL, follow the Linux instructions. That
installs s0ma inside WSL. If you need to tell macOS from Linux, use `uname -s`.

```text
macOS, Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh
Windows:       powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

If the shell still cannot find uv, use its full path for this and every
later uv command. Use the folder the installer named. The usual paths are

```text
macOS, Linux:  ~/.local/bin/uv --version
PowerShell:    & "$env:USERPROFILE\.local\bin\uv.exe" --version
cmd.exe:       "%USERPROFILE%\.local\bin\uv.exe" --version
```

**Done when** `uv --version` prints a version.

## Step 2: s0ma

```text
uv tool install s0ma-lang
```

That one name installs the runtime, the `.s0ma` compiler, the `s0ma` command,
the s0ma server and studi0 at one version. If you need to find the folder
that holds `s0ma` and `s0ma-mcp`, run `uv tool dir --bin`.

If uv warns that this folder is missing from the PATH, tell the person
you'll make the commands available in future terminals. Then run

```text
uv tool update-shell
```

This updates the PATH for later sessions. If uv says the shell is already
set up, use the full path for this session. Check the install with

```text
s0ma --version
```

If this shell cannot find `s0ma`, use its full path for this and every later
s0ma command. Use the folder uv named. The usual paths are

```text
macOS, Linux:  ~/.local/bin/s0ma --version
PowerShell:    & "$env:USERPROFILE\.local\bin\s0ma.exe" --version
cmd.exe:       "%USERPROFILE%\.local\bin\s0ma.exe" --version
```

**Done when** `s0ma --version` prints a version.

## Step 3: Walk them through s0ma

Say in one line what is installed and where. Then print the walkthrough, and
follow it from its first step:

```text
s0ma walkthrough
```

It ships inside s0ma, so it always matches the s0ma that is installed. It
says what s0ma is and how the person will work with it, shows them around
studi0 on a finished example, and then asks which of three things they want:

- **A demo.** That is the walkthrough's second part, so carry on in it. Run
  its first command from the chosen parent folder.
- **A new project.** Follow "2) A new project" below.
- **An existing project.** Follow "3) Evaluate an existing project" below.

The walkthrough opens its example with `s0ma studi0 --sample`. s0ma builds
that example in a temporary folder of its own and removes it, so the rule
about temporary folders stands: you still make none.

**Done when** the person has answered the walkthrough's question, and what
they chose is done as its part of the walkthrough, or its section below, says.

For more detail on the route they chose, read what ships inside the install.

```text
s0ma docs show journey:s0ma-with-claude
s0ma docs show journey:first-project
s0ma docs show journey:retrofit-existing-codebase
```

The first is written for Claude. Its `s0ma` commands are the same in any agent.
If you use another agent, skip Claude's setup commands wherever you see
them, including in command output and a project's `AGENTS.md`. Keep the
project's s0ma authoring rules. Where the server's tools are missing, use
the `s0ma` command.

## 2) A new project

1. Ask in one sentence what they want to build.
2. Pick a short folder name in lowercase words joined by hyphens, such as
   `recipe-box`, and say it. Never write into a folder that already exists.
3. Create it from the chosen parent folder. Add `--template service`
   for a multi-feature application, `--template library` for something other
   code imports, or `--template cli` for a command-line tool, when one fits:

   ```text
   s0ma new project <name>
   ```

4. Author what they asked for in the new project's `.s0ma` files. Never edit
   anything under `build/`: it is generated.
5. From inside the new folder:

   ```text
   s0ma check
   s0ma build .
   ```

6. Show studi0 on it, as in step 2 of the walkthrough's demo, and say what
   was built.

**Done when** the build passes and studi0 shows the project.

## 3) Evaluate an existing project

1. Ask which folder.
2. Run:

   ```text
   s0ma adopt scan <folder>
   ```

   It only reads. It writes nothing anywhere.
3. Report what it found: how many modules, which are leaves, what it could not
   parse, and the order it proposes.

Do not run `s0ma adopt init` unless they ask. It writes into their project, so
say first what it would write.

**Done when** you have reported the scan.

## From here

s0ma works through you from here, through the `s0ma` command. There is nothing
to restart. In Claude, two extras are optional:

- s0ma's own tools in Claude, the s0ma server.
- The s0ma plugin, for Claude Code only, which adds checks around each edit,
  starts the server for you, and brings guided commands such as `/s0ma:start`.

[s0ma in Claude](guides/claude-integration.md) says what each one adds. The
plugin starts the server itself, so connect the server by hand only without
the plugin. One or the other, never both: both gives two s0ma servers.

In another agent, the server is optional too. You can do everything on this
page with the `s0ma` command.

If the person wants the server, use your agent's MCP settings. Choose stdio,
give the full path to `s0ma-mcp` and leave the arguments empty. Some agents
need to reload their tools or restart. Check that you can call `project_status`
before you say the server is connected.

If `s0ma doctor` or `s0ma new project` prints a `claude mcp add s0ma -- ...`
line or names the Claude plugin, skip those instructions in other agents.

To remove s0ma: `uv tool uninstall s0ma-lang`. Problems go to
<https://github.com/kn0w-thyself/s0ma/issues>, where an issue is public.

## If something goes wrong

| Where it stopped | What to do |
|---|---|
| uv would not install | Show what the installer printed. The person can install uv by hand from <https://docs.astral.sh/uv/getting-started/installation/>, and you carry on from step 2. |
| `uv` or `s0ma` is not found after it installed | Use the full path for your shell in step 1 or 2. |
| `s0ma walkthrough` is not a command | s0ma was installed here before, at a version older than 0.26.1, and `uv tool install` left it as it was. Ask the person if you may update it. If they say yes, run `uv tool upgrade s0ma-lang`, then step 3 again. |
| A project's Python failed with `No module named 's0ma'` | It was run with a `python` that does not have s0ma. Run it from the project folder as `uv run python ...`. |
| `uv tool install s0ma-lang` failed | Show what it printed, and stop. |
| Your sandbox or approval prompt held a command | Follow the sandbox rule above. Check whether approval already ran the command. If approval is unavailable or refused, stop and say what remains. |
| A `s0ma` command refused | Show what it printed, and look it up in [Troubleshooting](troubleshooting.md). |
