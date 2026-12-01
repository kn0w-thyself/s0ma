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

Two rules hold for the whole of it:

- Never run `--yes` before the person has answered the question in step 2.
- Never delete anything yourself, with `rm` or any other tool. The command in
  step 3 deletes only what s0ma put on this machine, by name, and it is the
  only thing that deletes.

## 1. See what is there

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

If the command does not run at all, say exactly what it printed and stop.

## 2. Say what will go, and ask

Say this:

> Removing s0ma deletes the copy installed on this machine: {versions}, about {size}. Your projects and your `.s0ma` files are not touched.
>
> Do you want to keep your settings, or remove everything?

{versions} is each `version` in `installed`, joined with "and". If
`installed` is empty, leave out the versions and the colon before them.
{size} is `software_bytes` in words, rounded, such as 410 MB or 1.2 GB.

When `unsent_feedback_drafts` is more than zero, add this to the question,
with {n} that number. Say "report" when it is one and "reports" when it is
more:

> You wrote {n} feedback report(s) and did not send them. Removing everything deletes them.

Ask it as one question with exactly three choices, and wait for the answer:

- **Keep my settings**
- **Remove everything**
- **Cancel**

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

Read what the command printed, then answer.

If it printed "s0ma is updating itself right now. Try again in a minute.",
nothing was deleted. Say this and stop:

> s0ma is updating itself right now. Try again in a minute.

If it printed "Nothing was deleted" with a reason, say the reason in plain
words and stop.

If it printed that s0ma is not installed on this machine, say the sentence
from step 1, then go to step 5.

Otherwise s0ma is removed. Say this, and include the sentence in braces only
when the command printed "Your settings are still in" a folder, with that
folder:

> s0ma is removed from this machine. {Your settings are still in `{folder}`.} s0ma's tools will not work in this conversation any more.

For each line that says something is still there because it is in use, or
because `s0ma-launch` itself runs on it, and that it goes later, say this
with its path:

> Something this conversation is using is still there: `{path}`. It goes once nothing runs on it, at the latest the next time Claude starts s0ma.

Read any other line that starts with "Left alone" or "Still there" back as
it is, so the person knows what stayed and why.

## 5. The one step that is left

Say this:

> One step is left, and it is Claude's: the s0ma plugin is still on. It does nothing now except say that s0ma is not set up. To take it off:
>
> - In a terminal: type `/plugin`, find s0ma, and uninstall it.
> - In the Claude Desktop app: remove the two entries you added to your Claude settings file to load s0ma, then close the app and open it again.

This step is the person's to take in Claude. Do not run anything for it, and
do not edit Claude's settings file yourself.
