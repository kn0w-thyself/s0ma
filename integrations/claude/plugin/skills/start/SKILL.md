---
name: start
description: "Start with s0ma, or learn it: says what s0ma is and how to work with it here, installs what is missing, and builds a first project or walks a small sample step by step in studi0. Use when someone wants to start with s0ma, asks what it is or how to use it, or runs /s0ma:start."
---

# Start with s0ma

This goes from nothing to a built project with studi0 open, in one
conversation. Stop for the person at most twice: once to install what is
missing, if anything is, and once to ask what to build. For someone who wants
to learn s0ma, the introduction in step 4 is that second stop. Everything else
you do, then say. The "show me" walk at the end also waits for them between
its steps.

The sentences in quotation blocks are said word for word. In them, say "this
Mac" on macOS, "this PC" on Windows and "this computer" on Linux.

## 1. See what is missing

Ask nothing yet. Run:

```bash
s0ma-launch status
```

It reads local files only and changes nothing. What it prints decides the
next step:

- **It fails with exit code 7** and says s0ma needs a small program called uv:
  uv is missing. s0ma cannot be installed or run without it, so both are
  missing.
- **`Runs here:` is `nothing yet`** and `Why:` says s0ma is not installed on
  this machine yet: only s0ma is missing.
- **`Runs here:` names a copy of s0ma**: nothing is missing. Go straight to
  step 4.
- **Anything else**, such as a `Why:` about a pinned version or about
  `S0MA_TOOLCHAIN`, or `s0ma-launch` not found at all: this is an install to
  repair, not a first run. Say what it printed and hand over to `/s0ma:setup`.

If s0ma is installed, run `s0ma-launch prefs` too. If its last line, the one
about whether this is a s0ma project, answers "yes", the folder this session
is in is already a s0ma project: skip the rest, and build what they ask,
following `/s0ma:build`. If its first line ends "In this project: s0ma is
off.", say so, say `/s0ma:on` turns it back on, and stop.

## 2. One question for everything that is missing

With no uv and no s0ma, ask:

> Two things are missing on this Mac: uv, a small tool s0ma uses to manage its own Python, and s0ma itself. Both go in your home folder, and nothing in your projects changes. Install them?

With uv there and only s0ma missing, ask:

> One thing is missing on this Mac: s0ma itself. It goes in your home folder, and nothing in your projects changes. Install it?

One yes covers all of it: do not ask again before any step below. On a no,
stop politely, and say that `/s0ma:start` picks up again any time.

## 3. Install, on the yes

1. **uv**, if it is missing, with its own installer for the system:
   - macOS or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. **s0ma**, with `s0ma-launch install`. A first install can take a few
   minutes on a slow connection; let its progress show.

There is no restart between the two. The plugin's `s0ma` and `s0ma-launch`
commands look for uv on the path and in the places uv's installers put it, so
they find it in this same session.

When both are done, say one short line, in this form, naming only what
happened (leave out "Installed uv" when uv was already there):

> Installed uv · Installing s0ma… done

If any step fails, say plainly what it printed and hand over to `/s0ma:setup`,
which holds the detailed checks. Do not try another way round.

s0ma's own tools in Claude arrive with the next session. For the rest of this
one, do everything through the `s0ma` command in the terminal. There is
nothing to restart for what follows, so do not ask them to. The close at the
end tells them about the next session in one sentence, which informs and asks
for nothing.

## 4. Ask what to build

> s0ma is ready. What do you want to build? One sentence is enough. Or say "show me" and I'll build a small sample so you can watch how it works.

When step 1 found nothing missing, begin the conversation here, and leave out
"s0ma is ready." when it was never in doubt.

For "show me", follow "Show me, one step at a time" at the end of this skill
instead of steps 5 to 7.

### When they want to learn s0ma

Someone may ask what s0ma is, how to use it, or to be taught or shown it,
rather than ask to build something. Steps 1 to 3 run for them as they do for
anyone. Then, in place of the question above, give this introduction. It ends
with its own offer, so do not ask the question as well.

> s0ma makes each part of your software say what it is for, what it promises, and what it must never do. I read that instead of guessing from the code, and the build refuses when the code and its description drift apart.
>
> Here you work with s0ma by talking to me. You say what you want built, and what must always or never happen. I write that into the project, check it, and build it. studi0 opens beside this chat and shows the parts and how they connect as they arrive.
>
> When I need a rule from you I will ask in plain words: what is this for, what must it always do, what must it never do. You never have to write the format yourself.
>
> Things you can ask for at any time:
> - "show me studi0", for the map of the project
> - "what is this part for?", and I answer from the project's own model
> - "bring s0ma into my existing code", and I start with one module and leave the rest alone
>
> The quickest way to see it is a small example. Shall I build a support agent step by step, so you can watch each part arrive in studi0? Say "show me", or tell me what you want to build.

Where there is no pane beside the chat, as in the terminal, the sentence
"studi0 opens beside this chat and shows the parts and how they connect as
they arrive." is "studi0 runs in your browser and shows the parts and how they
connect as they arrive." instead, and the rest is the same.

Then wait for them, as you would for the answer to the question.

- **"show me"**: follow "Show me, one step at a time" at the end of this
  skill, and skip its step 1, because the introduction already said what s0ma
  is.
- **What they want to build**: go on from step 5.

## 5. Create and build, without another question

1. **Name the folder.** Pick a short, plain name from what they said, in
   lowercase words joined by hyphens, such as `recipe-box`, and say it. It
   is created inside the folder this session is in. If a folder of that name
   is already there, pick another; never write into one that exists.
2. **Create it.** Choose the template that fits what they described:
   `--template service`, `--template library`, `--template cli`, or no
   template for the smallest starter. The `/s0ma:new` skill says what each one
   is for. Leave the mode at its default. Then author what they asked for in
   the new project, following `/s0ma:build`.
3. **Build it and check it**, from inside the new folder:

   ```bash
   s0ma check
   s0ma build .
   s0ma inspect --all
   ```

4. **Report in one line**, in this form, with the real numbers:

   > Created recipe-box in this folder · Built 3 modules, 7 parts · All checks pass

   Take every part of it from what the commands printed. The modules are the
   number on the build's `Build complete:` line. The parts are the sum of the
   `Components` column `s0ma inspect --all` prints. Say "All checks pass" only
   when `s0ma check` printed "No errors." and the build printed no error and no
   warning. A build that has either prints a `Results:` line with the counts; a
   clean build prints none.

   A warning is not a failure, but it was printed, so say it: put its count and
   its code in place of "All checks pass", for example "Checks pass, with 1
   warning: HOST_RUNTIME_UNDECLARED". Do not change anything to make a warning
   go away unless the person asks. If a check did not pass, say that plainly
   instead, and what it said.

## 6. Show studi0, without asking

Start it and show it as the `/s0ma:studi0` skill says. Then say:

> It's built, and studi0 is open beside the chat. That's your app as a live map: every part and how they connect. It updates as I build.

Where there is no pane beside the chat, as in the terminal, the first sentence
is "It's built, and studi0 is running at <address>." with the address studi0
printed, and the rest is the same.

## 7. Close

> Tell me what to change, or ask how any part works. Two things you can say any time: "always use s0ma" and "always show studi0".

When this session installed s0ma, say this after it:

> s0ma works through me in this session already. Its own tools in Claude are there from the next session you start, and there is nothing you need to do for that.

From here on, work in the project as `/s0ma:build` says. When they say either
of those two things, do what the `/s0ma:preferences` skill says.

## Show me, one step at a time

For "show me", build s0ma's own sample one step at a time while studi0 shows
each step land, and let the person set the pace. The walk's steps ship inside
s0ma, so they always match the s0ma that is installed. Print them, and follow
them from the first step to the last:

```bash
s0ma walkthrough
```

Skip the walk's step 1 when the person heard the introduction in step 4 of
this skill, which already said what s0ma is. If the command fails, say
plainly what it printed and stop.

When the walk reaches its close, say:

> Tell me what to change, or ask how any part works. Or tell me what you want to build. Two things you can say any time: "always use s0ma" and "always show studi0".

When this session installed s0ma, say this after it, as step 7 of this skill
does:

> s0ma works through me in this session already. Its own tools in Claude are there from the next session you start, and there is nothing you need to do for that.

From here on, work in the project as `/s0ma:build` says. When they say either
of those two things, do what the `/s0ma:preferences` skill says.
