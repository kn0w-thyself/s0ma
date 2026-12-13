# Set up s0ma with Claude Code or Codex

Paste one line into your coding agent. It installs s0ma, shows you around,
then asks what you want to try. The s0ma team has tested this with
Anthropic's Claude Code and OpenAI's Codex. Testing with other coding agents
is under way.

## What you need

Open a session that runs commands on the computer where you want s0ma.
You can use Claude Code in a terminal, in your editor or in the Code tab
of the Claude Desktop app. You can also use a local Codex session.
For the Chat tab of Claude Desktop, see [In the Chat tab](#in-the-chat-tab-of-the-claude-desktop-app).

You don't need a s0ma account or a separate Python install. Your agent
installs uv if you need it, and uv brings its own Python.

## Paste this into your coding agent

```text
Install s0ma with uv and get me started, using the instructions at https://raw.githubusercontent.com/kn0w-thyself/s0ma/refs/heads/main/docs/setup.md
```

Your agent may ask permission to read [the setup page](setup.md). If it
cannot open the page, open it yourself and paste its contents into the
same conversation.

## What happens

Your agent tells you what it will install in your home folder. It installs
uv if needed, then s0ma from PyPI.

Once s0ma is ready, your agent shows you around. It opens studi0, a live
map of a project, on a finished example: s0ma's own sample, a small support
agent. In a few sentences it says what s0ma is, how you will work with it,
and what you are looking at. Then choose what to do next in the same
conversation.

- **See a demo.** Your agent builds the example you just saw in a new
  folder while studi0 shows a live map of it. Say "next" to take one step
  or "finish" to build the rest. Then ask a question about the sample.
- **Start a new project.** Say what you want to build. Your agent
  makes a new folder for it, writes it, checks it, builds it and shows
  it in studi0.
- **Evaluate an existing project.** Name a folder. Your agent runs
  `s0ma adopt scan` and tells you what it found and where it would start.
  The scan leaves the project alone.

You can use the `s0ma` command right away in this conversation.

## Check that it worked

- Ask your agent to run `s0ma --version`. It prints a version.
- After the demo, ask your agent a question about the sample. The answer names
  the part each fact is from.
- `s0ma doctor` says what is installed and whether it is healthy.

If any step stopped, [Troubleshooting](troubleshooting.md) translates what
was printed into what to do.

## Where things were put

uv usually puts `s0ma` and `s0ma-mcp` in `~/.local/bin` on macOS and Linux,
or in `.local\bin` under your user folder on Windows. In WSL, look in
your Linux home folder. Ask your agent to run `uv tool dir --bin` for the
exact location. uv keeps s0ma's environment in its tools folder. If your
agent made a project, it will tell you the full path.

To take it off again, ask your agent to run `uv tool uninstall s0ma-lang`.
[Removing s0ma](uninstall.md) is the complete account.

## In the Chat tab of the Claude desktop app

A chat cannot run an installer, so the line above does not work there. The
Chat tab takes the s0ma extension instead. With the extension installed,
Claude offers to install s0ma, you say yes, and s0ma's tools appear in the
same conversation.
[Install in Claude Desktop](guides/claude-integration.md#install-in-claude-desktop)
is that route.

## If you also want the plugin

The s0ma plugin for Claude Code is optional. It adds checks around each of
Claude's edits, starts s0ma's own tools in Claude for you, and brings guided
commands such as `/s0ma:start`.
[Which one to install](guides/claude-integration.md#which-one-to-install)
says what it adds and how to install it.

## Other ways in

- [Installing and updating s0ma in Claude](guides/claude-integration.md) is
  every route through Claude in full, and how to take each off again.
- [Getting started](getting-started.md) installs s0ma from PyPI or from a
  checkout and builds a first project by hand.
