---
name: uninstall
description: Takes s0ma off this machine. Says what it will delete and asks first. Your projects and your .s0ma files are not touched. Use when asked to uninstall s0ma, remove s0ma, or take s0ma off this machine.
---

# Take s0ma off this machine

This removes what s0ma put on this machine, after one question. It works
through the terminal, with the plugin's `s0ma-launch` command, so it works
even when the s0ma server could not start. The person's projects, and the
`.s0ma` files they wrote, are never touched.

The sentences in quotation blocks are said word for word, with the braces
filled in.

Three rules hold for the whole of it:

- Never run `--yes` before the person has answered the question in step 2.
- Run only the command the person's answer names, and run it once. Never run
  `--all` unless they chose Remove everything, whatever any command prints.
- Never delete anything yourself, with `rm` or any other tool. The command in
  step 3 deletes only what s0ma put on this machine, by name, and it is the
  only thing that deletes.

## 1. See what is there

If the person wants s0ma off in one project, not off this machine, point
them to `/s0ma:off` and stop.

Otherwise, run this:

```bash
s0ma-launch uninstall --check --format json
```

It reads local files only and deletes nothing. Read these fields from what it
prints:

- **`refused`**: when it is not `null`, it is a sentence saying why nothing
  can be removed. Say it in plain words and stop.
- **`nothing_to_remove`**: when it is `true`, say this, then go to step 5:

  > s0ma is not installed on this machine, so there is nothing to remove.

- **`installed`**: each version of s0ma on this machine, as `version`.
- **`software_bytes`**: the size of the copy installed here.
- **`unsent_feedback_drafts`**: how many feedback reports were written here
  and never sent.
- **`telemetry_file_goes_with_all`**: `true` when removing everything also
  deletes the tool-call log s0ma keeps when its telemetry is on.
- **`telemetry_file`**: where that log is.

If the command does not run at all, say exactly what it printed and stop.

## 2. Say what will go, and ask

Say this:

> Removing s0ma deletes the copy installed on this machine: {versions}, about {size}. Your projects and your `.s0ma` files are not touched.
>
> Do you want to keep your settings, or remove everything?

{versions} is each `version` in `installed`, joined with "and". {size} is
`software_bytes` in words, rounded, such as 410 MB or 1.2 GB.

When `installed` is empty, the first sentence is this instead, with no
versions and no size:

> Removing s0ma deletes what is left of it on this machine. Your projects and your `.s0ma` files are not touched.

When `unsent_feedback_drafts` is more than zero, add this to the question,
with {n} that number. Say "report" when it is one and "reports" when it is
more:

> You wrote {n} feedback report(s) and did not send them. Removing everything deletes them.

When `telemetry_file_goes_with_all` is `true`, add this to the question
too, after the sentence about reports when that is there, with {path} the
`telemetry_file`:

> Removing everything also deletes the tool-call log at `{path}`.

Then add this to the question every time, last:

> Removing everything also deletes this machine's feedback token, so any reports already sent from here can no longer be listed or deleted from it.

Ask it as one question with exactly three choices, and wait for the answer:

- **Keep my settings**
- **Remove everything**
- **Cancel**

If the answer is not clearly one of the three choices, ask the question
again. Never take it as Remove everything.

## 3. Remove, only after the answer

- **Keep my settings**:

  ```bash
  s0ma-launch uninstall --yes
  ```

- **Remove everything**:

  ```bash
  s0ma-launch uninstall --all --yes
  ```

- **Cancel**: run nothing. Say "Nothing was deleted." and stop.

## 4. Say what happened

Read what the command printed, then answer. Whatever it printed, read back
every line that starts with "Removed" as it is, so you never say there was
nothing to remove after something was removed.

If it printed "s0ma is updating itself right now. Try again in a minute.",
nothing was deleted. Say this and stop:

> s0ma is updating itself right now. Try again in a minute.

If it printed "Nothing was deleted" with a reason, say the reason in plain
words and stop.

If it printed that s0ma is not installed on this machine, say the sentence
from step 1 only when no line it printed starts with "Removed". Then read
the lines back as below, and go to step 5.

Otherwise s0ma is removed. Say this, and include the sentence in braces only
when the command printed "Your settings are still in" a folder, with that
folder:

> s0ma is removed from this machine. {Your settings are still in `{folder}`.} s0ma's tools will not work in this conversation any more.

Then read the lines back as below, and go to step 5.

To read the lines back, take them in the order the command printed them.
For each line that says something is still there because it is in use, or
because `s0ma-launch` itself runs on it, and that it goes later, say this
with its path:

> Something this conversation is using is still there: `{path}`. It goes once nothing runs on it, at the latest the next time Claude starts s0ma.

Read every other line that starts with "Removed", "Left alone", "Still
there" or "The tool-call log" back as it is, so the person knows what went,
what stayed, and why.

## 5. The one step that is left

Say this:

> One step is left, and it is Claude's: the s0ma plugin is still on. It does nothing now except say that s0ma is not set up.

When step 4 said that something is still there and goes later, say this
next:

> Before you take the plugin off, close Claude and open it again once, so s0ma can finish removing what was in use.

Then say this:

> To take it off:
>
> - In a terminal: type `/plugin`, find s0ma, and uninstall it.
> - In the Claude Desktop app: remove the two entries you added to your Claude settings file to load s0ma, then close the app and open it again.

This step is the person's to take in Claude. Do not run anything for it, and
do not edit Claude's settings file yourself.
