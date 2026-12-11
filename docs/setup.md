# Set up s0ma with a coding agent: steps for the agent

This page is written for an AI coding agent that can run shell commands. It
has been run with Claude Code and with Codex. With any other agent the same
steps apply, but they have not been tested there.

A person pasted a line that sent you here and asked you to install s0ma with
uv. s0ma is published by kn0wthyself as `s0ma-lang` on PyPI. These steps
install it with uv, then start the person on one of three things, in this
same session.

The same route, written for the person, is [the quick start](quick-start.md).
Links on this page are relative to
<https://github.com/kn0w-thyself/s0ma/blob/main/docs/>.

## Rules you keep

- **Say what each step does, run it, and say what it printed.**
- **Never ask for a password, a token or an account.** Nothing here needs one.
- **If a step fails, stop.** Show the person what was printed, and look the
  message up in [Troubleshooting](troubleshooting.md). Do not try another way
  round. A command your own sandbox or approval prompt holds back has not
  failed: the next rule says what to do.
- **Your sandbox is not a failed step.** Several steps need the network or
  write to the person's home folder: uv's installer,
  `uv tool install s0ma-lang`, `uv tool update-shell`, and the first `uv run`
  in a project, which installs what the project needs and may download a
  Python. studi0 keeps running and listens on a local port. Codex's default
  sandbox, for one, keeps the network off and blocks writes outside the
  project. If your sandbox or approval prompt refuses or holds one of these
  commands, that is your harness, not a failed step. Ask the person to
  approve it the way your harness does, then run the same command again.
  Never get round a refusal by installing somewhere else, such as inside the
  project folder. If the person says no, stop and say what is not installed.
- **Change nothing inside the person's existing projects.** uv and s0ma go in
  their home folder. A new project goes in a new folder.
- **Do not run `python3`, `pip` or `git` to look for them.** On a Mac that
  opens a system dialog. s0ma needs only uv, and uv brings its own Python.
- **Run a project's own Python through uv.** Code in a project, such as
  `bootstrap/main.py` in the demo, is run from the project folder as
  `uv run python bootstrap/main.py`, with its arguments after it. Never call
  `python` or `python3` yourself. A build may end with
  `verify: python bootstrap/main.py`; run that through `uv run` too.
- **Make no temporary folder.** Work in the folder this session is in, and say
  the full path of anything you create.

## Consent

The person's own message asked you to install s0ma with uv. That is their yes.
Say in one sentence what you are about to install and where, then install:

> I'll install uv, if it is missing, and s0ma, both in your home folder. Nothing in your projects changes.

Ask first only if their message did not ask for an install. Their yes covers
what this page installs. It does not stand in for an approval your own harness
asks them for.

## Before you start: where are you running?

- **You can run shell commands.** This is Claude Code in a terminal or an
  editor, the Code tab of the Claude Desktop app, Codex, or any other coding
  agent with a shell. Follow every step.
- **You cannot run shell commands.** This is a chat, such as the Chat tab of
  the Claude Desktop app. You cannot install anything from here, so say so and
  stop. Ask the person to paste the same line into a coding agent that can run
  commands: Claude Code, the Code tab of the Claude Desktop app, or Codex. One
  exception: if this chat has a tool
  named `s0ma_install`, the person already has the s0ma extension, and you
  install s0ma by asking them and then calling that tool.
  [Install in Claude Desktop](guides/claude-integration.md#install-in-claude-desktop)
  is that route.

## Step 1: uv

Check for it:

```text
uv --version
```

If it is missing, install it with uv's own installer. Use what the session
tells you about the system; if it says nothing, `uname -s` answers on macOS
and Linux.

```text
macOS, Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh
Windows:       powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

uv lands in `~/.local/bin`, and on Windows in `%USERPROFILE%\.local\bin`. That
folder may not be on the path in this same session. If `uv` is not found, use
its full path:

```text
macOS, Linux:  ~/.local/bin/uv --version
Windows:       %USERPROFILE%\.local\bin\uv.exe --version
```

**Done when** `uv --version` prints a version.

## Step 2: s0ma

```text
uv tool install s0ma-lang
s0ma --version
```

That one name installs all of s0ma at one version: the runtime, the `.s0ma`
compiler and the `s0ma` command, the s0ma server and studi0. It puts `s0ma`
and `s0ma-mcp` in uv's tool folder, usually `~/.local/bin`, and on Windows
`%USERPROFILE%\.local\bin`.

If uv warns that this folder is not on the PATH, say so in one line, then run:

```text
uv tool update-shell
```

It adds one line to the shell's startup file, so later sessions find `s0ma`.
This session does not. For the rest of it, call s0ma by its full path, in the
folder uv's warning named: `~/.local/bin/s0ma`, or
`%USERPROFILE%\.local\bin\s0ma.exe` on Windows. Do the same if `s0ma` is not
found.

**Done when** `s0ma --version` prints a version.

## Step 3: Ask what they want

Say in one line what is installed and where. Then ask this, word for word:

> s0ma is ready. Do you want to 1) walk through the support-agent demo, 2) sketch a new s0ma project, or 3) evaluate an existing project for s0ma?

For more detail on any of the three, read what ships inside the install:

```text
s0ma docs show journey:s0ma-with-claude
s0ma docs show journey:first-project
s0ma docs show journey:retrofit-existing-codebase
```

The first is written for Claude. Its `s0ma` commands are the same in any agent.

## 1) The support-agent demo

Build s0ma's own sample one step at a time while studi0 shows each step land.
The person sets the pace. Everything you say about the sample comes from what
s0ma prints. If a command fails, or its JSON has `"ok": false`, say what it
printed and stop.

**Always pass `--step`.** Without it the whole sample is built at once.

1. Lay down the bare project, from the folder this session is in:

   ```text
   s0ma new project --sample --step 0 --format json
   ```

   Keep from its JSON: `project_root`, `called`, `example_question` and
   `step.of`. If it refuses because the sample is already here, its JSON
   carries `project_root` and `at_step`. Say that the sample is already here
   at that step, run step 3's command with `at_step` as `<n>`, which changes
   nothing and gives you the same fields, show studi0, and carry on from the
   step after it.

2. Start studi0 on that folder, as a command that keeps running in the
   background:

   ```text
   s0ma studi0 --no-open <project_root>
   ```

   Read the address from the first line it prints. Where the session can show
   a web page beside the chat, as the Claude Desktop app can, open it there,
   and say this once:

   > studi0 is open beside the chat. If it looks cramped, drag the pane's edge to make it wider, or open the same address in your own browser.

   Leave the page at the pane's own size. Do not set a phone or tablet size on
   it. Where the session cannot show a page, give the address as a link. The
   page says nothing is built yet. That is right for now. Its warning about a
   missing bootstrap file is expected before step 1: do not pass it on.

   If you cannot keep a command running in the background, give the person
   the command to run in a terminal of their own, with s0ma's full path if
   `s0ma` was not found in this session. Carry on when they give you the
   address it printed.

3. Say that you will build `called` one step at a time, and that each step
   appears in studi0 as it lands. Then, for each step `<n>` from 1:

   ```text
   s0ma new project <project_root> --sample --step <n> --format json
   ```

   After each step but the last, say the JSON's `line`, then this, and wait:

   > Say "next" to go on, or "finish" and I'll build the rest.

   On "finish", run the command once with `step.of` as `<n>`. The last step's
   JSON says `"finished": true`.

4. After the last step, from `project_root`:

   ```text
   s0ma check
   s0ma build .
   s0ma inspect --all
   ```

   Say "all checks pass" only when `s0ma check` printed "No errors." and the
   build printed no error and no warning. Otherwise say what was printed.

   The build ends with `verify: python bootstrap/main.py`. If the person
   wants to see the agent answer, run it through uv, from `project_root`:

   ```text
   uv run python bootstrap/main.py "What are your hours?"
   ```

   The first time, uv makes a `.venv` folder in the project and installs what
   the project needs into it.

5. Invite the person to ask a question about it, offering
   `example_question`. Answer from what the project declares about itself:

   ```text
   s0ma inspect <module> --format json
   ```

   for each module the question touches. Do not read the `.s0ma` sources or
   the `build/` folder to answer. Say which part each fact comes from.

**Done when** the question is answered from `s0ma inspect`.

## 2) A new project

1. Ask in one sentence what they want to build.
2. Pick a short folder name in lowercase words joined by hyphens, such as
   `recipe-box`, and say it. Never write into a folder that already exists.
3. Create it, from the folder this session is in. Add `--template service`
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

6. Show studi0 on it, as in step 2 of the demo, and say what was built.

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

In another agent, the server is optional too. `s0ma-mcp` is an MCP server on
stdio that takes no arguments, so an agent that speaks MCP registers it its
own way. s0ma's own output can name Claude's commands, such as a
`claude mcp add s0ma -- ...` line from `s0ma doctor` or `s0ma new project`, or
the plugin. An agent other than Claude skips those lines rather than running
them.

To remove s0ma: `uv tool uninstall s0ma-lang`. Problems go to
<https://github.com/kn0w-thyself/s0ma/issues>, where an issue is public.

## If something goes wrong

| Where it stopped | What to do |
|---|---|
| uv would not install | Show what the installer printed. The person can install uv by hand from <https://docs.astral.sh/uv/getting-started/installation/>, and you carry on from step 2. |
| `uv` or `s0ma` is not found after it installed | Use the full path in `~/.local/bin`, or `%USERPROFILE%\.local\bin` on Windows. For `s0ma`, run `uv tool update-shell` so later sessions find it. |
| A project's Python failed with `No module named 's0ma'` | It was run with a `python` that does not have s0ma. Run it from the project folder as `uv run python ...`. |
| `uv tool install s0ma-lang` failed | Show what it printed, and stop. |
| Your sandbox or approval prompt refused a command | That is your harness, not a failed step. Ask the person to approve it the way your harness does, then run the same command again. Never install somewhere else instead. If they say no, stop and say what is not installed. |
| A `s0ma` command refused | Show what it printed, and look it up in [Troubleshooting](troubleshooting.md). |
