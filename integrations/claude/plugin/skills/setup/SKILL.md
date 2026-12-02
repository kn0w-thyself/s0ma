---
name: setup
description: "Get s0ma working here: check uv, install the toolchain, and finish with a health check. Use when s0ma is missing, its tools are absent, or it was just installed."
---

# Set s0ma up

`/s0ma:start` is the quick way in: one question, then s0ma installed and a
project built. This skill is the detailed one, for checking each step and for
repairing an install.

Work the steps in order. Stop at the first one that fails and fix that one; the
later steps depend on it. Everything here runs in the terminal, so it still
works when the s0ma server is dead — which is the usual reason someone is
reading this.

If any command answers that it is not built yet, this is a preview build: say
exactly what it printed and stop.

## 1. Is uv on this machine?

Run `command -v uv`.

- It prints a path: go to step 2.
- It prints nothing: s0ma cannot start at all without uv, so this is the whole
  problem. Offer the one command for their platform, and **ask before running
  it** — it installs a program on their machine:
  - macOS or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
  - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

  The reference is <https://docs.astral.sh/uv/getting-started/installation/>.
  There is no restart after it. The plugin's `s0ma` and `s0ma-launch`
  commands look for uv on the path and in the places uv's installers put it,
  so they find it in this same session. s0ma's own tools in Claude arrive with
  the next session; until then, work through the `s0ma` command in the
  terminal, and do not ask the person to restart.

## 2. What does s0ma think is going on?

Run `s0ma-launch status`. It reads local files only and contacts nothing. Read
its "Runs here", "Why" and "Next step" lines back to the person in your own
words.

If `s0ma-launch` is not found, the plugin's own programs are not on the path:
check that `/plugin` lists s0ma as enabled, then restart Claude.

If step 1 found uv but the session still began by saying s0ma is not set up
here, the plugin could not find uv when the session started. The plugin looks
on the path and in the places uv's own installers use. Installing uv the normal
way, with the command in step 1, puts it in one of those; then start a new
session. There is no setting to fill in for it.

## 3. Install s0ma when nothing is installed

Ask first. Say what it does: it downloads the s0ma toolchain into s0ma's own
directory in their home folder. Nothing in their project changes.

Then run `s0ma-launch install` and let its progress show. A first install takes
a few minutes on a slow connection.

## 4. Keep it current

Each version of the plugin brings its own version of s0ma. When the plugin is
updated, the line a session begins with says a newer s0ma came with it, and
`/s0ma:update` installs it. `/s0ma:update` also covers checking, updating by
hand and pinning a project.

To change the update setting, the person asks you, and you run
`s0ma-launch set update auto`, `s0ma-launch set update notify` or
`s0ma-launch set update off`. It is saved on this machine. `/s0ma:update`
says what each value does here.

The plugin is separate, and Claude only auto-updates marketplaces that are
Anthropic's own. Tell the person how to turn it on for ours — `/plugin`,
Marketplaces, kn0wthyself, Enable auto-update — and leave them to do it.

## 5. Prove it works

Run `s0ma doctor`. Report its findings plainly, worst first, and say what each
one means for what they were trying to do. If it ends in `ok`, tell them s0ma
is ready and offer `/s0ma:new` for a new project or `/s0ma:retrofit` for code
they already have.

When this session installed s0ma, end with this sentence. It tells them and
asks for nothing:

> s0ma works through me in this session already. Its own tools in Claude are there from the next session you start, and there is nothing you need to do for that.
