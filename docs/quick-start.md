# Quick start: ask Claude to set s0ma up

The fastest way to start with s0ma is to let Claude install it. You paste one
line, Claude installs s0ma and says what it is doing as it goes, then shows
you around, asks what you want to do, and carries on in the same conversation.

## What you need

- **Claude Code.** In a terminal, in your editor, or in the Code tab of the
  Claude desktop app. The Chat tab cannot install software; see
  [In the Chat tab](#in-the-chat-tab-of-the-claude-desktop-app) below.

That is all. There is no account to create, and you do not have to install
Python. Claude installs uv, the one small program s0ma needs, if you do not
have it, and uv brings its own Python.

## Paste this into Claude

```text
Install s0ma with uv and get me started, using the instructions at https://raw.githubusercontent.com/kn0w-thyself/s0ma/refs/heads/main/docs/setup.md
```

"With uv" is what lets Claude install without stopping to ask you how. The
address is [the setup file](setup.md), a page of steps written for Claude to
follow. You can read it first: it is short, and it is everything Claude is
asked to do.

## What happens

1. **Claude says what it will install**: uv, if it is missing, and s0ma, both
   in your home folder. Nothing in your projects changes.
2. **Claude installs them**, uv first and then s0ma from PyPI, and tells you
   what it did.
3. **Claude shows you around.** It opens studi0, a live map of a project,
   beside the chat or as a link, on a finished example: s0ma's own sample, a
   small support agent. In a few sentences it says what s0ma is, how you will
   work with it, and what you are looking at in studi0. If the pane beside
   the chat is narrow, drag its edge to make it wider.
4. **Claude asks what you want to do next**, one of three things:
   - **See a demo.** Claude builds the example you just saw in a new folder,
     one step at a time, and each step appears in studi0 as it lands. Say
     "next" for each step, or "finish" for the rest. At the end, ask it a
     question about the agent: the answer comes from what the project
     declares about itself.
   - **Start a new project.** Say in one sentence what you want to build.
     Claude makes a new folder for it, writes it, checks it, builds it and
     shows it in studi0.
   - **Evaluate an existing project.** Name a folder. Claude reads it with
     `s0ma adopt scan`, which changes nothing, and tells you what it found
     and where it would start.

There is no new session to start and nothing to restart. s0ma works through
Claude from the first answer.

## Check that it worked

- Ask Claude to run `s0ma --version`. It prints a version.
- After the demo, ask Claude a question about the sample. The answer names
  the part each fact is from.
- `s0ma doctor` says what is installed and whether it is healthy.

If any step stopped, [Troubleshooting](troubleshooting.md) translates what
was printed into what to do.

## Where things were put

The two s0ma commands, `s0ma` and `s0ma-mcp`, are in `~/.local/bin`, or
`%USERPROFILE%\.local\bin` on Windows. uv is there too if Claude installed
it; if you already had uv, it stays where it was. uv keeps s0ma's own
environment in its tools folder. A project Claude made for you is in the
folder the session was in, and Claude said its path.

To take it off again, ask Claude to run `uv tool uninstall s0ma-lang`.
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
