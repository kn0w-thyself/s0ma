# Quick start: ask Claude to set s0ma up

The fastest way to start with s0ma is to let Claude install it. You paste one
line, Claude installs what is missing and says what it is doing as it goes,
and one command of yours starts your first project.

## What you need

- **Claude Code.** In a terminal, in your editor, or in the Code tab of the
  Claude desktop app. The Chat tab cannot install software; see
  [In the Chat tab](#in-the-chat-tab-of-the-claude-desktop-app) below.
- **On Windows, Git for Windows.** Claude Code uses it to fetch the plugin and
  to run the plugin's checks.

That is all. There is no account to create, and you do not have to install
Python. Claude installs uv, the one small program s0ma needs, if you do not
have it.

## Paste this into Claude

```text
Set up s0ma for me. Follow the setup instructions at https://raw.githubusercontent.com/kn0w-thyself/s0ma/refs/heads/main/docs/setup.md and walk me through each step.
```

The address is [the setup file](setup.md), a page of steps written for Claude
to follow. You can read it first: it is short, and it is everything Claude is
asked to do.

## What happens

1. **Claude reads the setup file** and tells you where it is running and what
   is missing on your computer.
2. **Claude asks you once** whether to install what is missing: uv, and the
   s0ma plugin for Claude Code. Both go in your home folder, and nothing in
   your projects changes. Say yes.
3. **Claude installs them** and tells you what it did.
4. **Claude hands over to you**, because the last two steps are yours.

## The two steps that are yours

1. **Start a new Claude Code session** in the folder where you want your first
   project. A plugin is loaded when a session starts, so the one you installed
   in is too early for it.
2. **Type `/s0ma:start`.** It asks once before it installs s0ma itself, then
   asks what you want to build. Say "show me" and it builds a small sample one
   step at a time, opens studi0, and invites a question about what it built.
   studi0 opens beside the chat in the desktop app, and in a terminal Claude
   gives you its address.

s0ma works through Claude from that first session. Its own tools in Claude are
there from the session after that, and you do nothing to get them.

## Check that it worked

- In the new session, `/s0ma:start` is offered when you type `/s0ma`.
- After the sample is built, ask Claude a question about it. The answer comes
  from the project's own model, and Claude says which part each fact is from.
- `/s0ma:doctor` says what is installed and whether it is healthy.

If any step stopped, [Troubleshooting](troubleshooting.md) translates what
was printed into what to do.

## In the Chat tab of the Claude desktop app

A chat cannot run an installer, so the line above does not work there. The
Chat tab takes the s0ma extension instead. With the extension installed,
Claude offers to install s0ma, you say yes, and s0ma's tools appear in the
same conversation.
[Install in Claude Desktop](guides/claude-integration.md#install-in-claude-desktop)
is that route.

## Until the public catalog opens

The line above installs the plugin from the kn0wthyself catalog,
`kn0w-thyself/claude-plugins`. That catalog opens once the release that offers
this route has passed its first-run test. Until it is open, Claude stops at
that step and says so, and the plugin installs from a copy of this repository
instead:
[What the next release holds](guides/claude-integration.md#what-the-next-release-holds)
has those steps.

## Other ways in

- [Installing and updating s0ma in Claude](guides/claude-integration.md) is
  the same route in full: every command, how updates behave, and how to take
  it all off again.
- [Getting started](getting-started.md) installs s0ma from PyPI or from a
  checkout, with no plugin, and builds a first project by hand.
