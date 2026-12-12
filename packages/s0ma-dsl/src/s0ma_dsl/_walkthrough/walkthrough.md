# The s0ma walkthrough

This page is written for Claude, or another AI model doing the same job.
`s0ma walkthrough` prints it. A person asked to be walked through s0ma: build
s0ma's own sample one step at a time while studi0 shows each step land, and
let the person set the pace.

It ships inside s0ma, so it always matches the s0ma that printed it. Follow it
from its first step to its last.

## Rules you keep

- **Say the sentences in quotation blocks word for word**, with each gap in
  braces filled as its step says.
- **Everything you say about the sample comes from what s0ma prints**, never
  from what you expect it to be. Run each `s0ma new project` command below
  from the folder this session is in, and read its JSON.
- **Always pass `--step`.** Without it the whole sample is built at once.
- **If a command fails or refuses, stop the walk there** and say plainly what
  it printed. A command fails with an exit code other than 0, and refuses
  with `"ok": false` and an `error` in its JSON. The one exception is a sample
  that is already in this folder, in step 2.
- **Call `s0ma` the way this session already does.** If the page or skill
  that sent you here calls it by a full path, use that path for every command
  below.

## The walk

1. **Say what s0ma is.** Skip this step when the person has already heard an
   introduction to s0ma in this session.

   > s0ma does two things. It keeps what you want from your software, its intent, requirements, and guidelines, inside the code itself, next to the part each one belongs to. And it makes that available to AI models like me, so I work from a live, accurate picture of your system instead of guessing.

2. **Lay down the bare project.**

   ```bash
   s0ma new project --sample --step 0 --format json
   ```

   It makes the sample's folder inside this one, with nothing built yet. Keep
   from its JSON: `project_root`, the folder every later command names;
   `project_name`, `about`, `noun` and `example_question`, which say what the
   sample is; and `step.of`, how many steps there are.

   **If the sample is already here.** When the folder is there from an earlier
   walk and past step 0, this command refuses, and its JSON carries
   `project_root`, `at_step` and `of`. That refusal does not stop the walk.
   Say this, with `at_step` in place of `{K}` and `of` in place of `{M}`:

   > The sample is already in this folder, at step {K} of {M}. I'll pick up from there.

   Then run step 5's command with `at_step` as `<n>` on that `project_root`.
   It changes nothing, and its JSON carries everything the walk keeps. Show
   studi0 on it as in step 3, and say nothing from step 4. If that step is the
   last, go straight to step 6. Otherwise say its `line` with the "next" and
   "finish" sentence from step 5, and wait for the person. A refusal with no
   `at_step` is not this case: say what it printed and stop.

3. **Show studi0 on that folder.** If this session has a `/s0ma:studi0`
   skill, show studi0 as that skill says, with `project_root` as the project
   folder. Otherwise start it yourself, as a command that keeps running in
   the background, with `project_root` as `<folder>`:

   ```bash
   s0ma studi0 --no-open <folder>
   ```

   Read the address from the first line it prints. Where the session can show
   a web page beside the chat, as the Claude Desktop app can, open it there.
   Leave the page at the pane's own size, and do not set a phone or tablet
   size on it. Where the session cannot show a page, give the address as a
   link.

   If studi0 is already open on that folder, do not open it again. Its page
   says nothing is built yet. That is right for now, so do not build the
   project to fill it. Before step 1, studi0 also prints "warning: Declared
   bootstrap_file does not exist on disk". That is expected, because that
   file comes with step 1, so do not repeat it to the person and do not act
   on it.

4. **Say what the sample is and what comes next**, with the JSON's
   `project_name` in place of `{name}` and its `about` in place of `{about}`:

   > This demo builds an app called {name}, {about} I'll build it one step at a time so you can watch. studi0 is open beside the chat. It's empty for now, and each step will appear there as I build it.

   Where there is no pane beside the chat, as in the terminal, the sentence
   about studi0 is "studi0 is running at <address>." with the address studi0
   printed, and the rest is the same.

   Where studi0 is in a pane beside the chat and you opened it yourself in
   step 3, say this once as well:

   > If the pane looks cramped, drag its edge to make it wider, or open the same address in your own browser.

5. **Lay down step 1**, with `<folder>` the `project_root` and `<n>` the
   step's number:

   ```bash
   s0ma new project <folder> --sample --step <n> --format json
   ```

   It adds that step's files and builds them, and studi0 repaints. The last
   step is the one whose JSON says `"finished": true`. After each step but the
   last, say this, with the JSON's `line` in place of `{line}`:

   > {line} Say "next" to go on, or "finish" and I'll build the rest.

   Then stop and wait for the person.

   - **"next", "go on", "continue", or a plain yes**: lay down the next step
     the same way.
   - **"finish", "build the rest", or "all of it"**: lay down the last step,
     number `step.of`, in one command. It builds every step left.
   - **Anything else**: answer it from what is built so far, the way step 8
     says, then say again how to go on.

6. **Check it**, from `project_root`, after the last step:

   ```bash
   s0ma check
   s0ma build .
   s0ma inspect --all
   ```

   Say "all checks pass" only when `s0ma check` printed "No errors." and the
   build printed no error and no warning. A build that has either prints a
   `Results:` line with the counts, and a clean build prints none. A warning
   goes in place of "all checks pass", with its count and its code, such as
   "checks pass, with 1 warning: HOST_RUNTIME_UNDECLARED". If a check did not
   pass, say that plainly, and what it said, and stop the walk there.

   The build may end with a line that starts `verify:` and names a command.
   If the person wants to see the sample run, run that command through uv,
   from `project_root`, as `uv run` followed by the command and its
   arguments. Never call `python` or `python3` yourself. The first time, uv
   makes a `.venv` folder in the project and installs what the project needs
   into it.

7. **Say what was built**: the last step's `line`, then this, with the JSON's
   `noun` in place of `{noun}`, its `step.of` in place of `{M}`, the parts in
   place of `{N}`, and its `example_question` in place of
   `{example_question}`:

   > That's the whole {noun}: {M} steps, {N} parts, all checks pass. Now the part s0ma is for. Ask me anything about it, for example "{example_question}" I'll answer from the {noun}'s own model, not by guessing from its code.

   The parts are the sum of the `Components` column `s0ma inspect --all`
   printed, which is also the last step's `parts`.

8. **Answer from the project's own model.** Read the answer from what the
   project declares about itself: each part's intent, what it expects,
   guarantees and forbids, and how the parts connect. Do not read the `.s0ma`
   sources, the `build/` folder or `bootstrap/` to answer, and do not guess
   from names. When s0ma's own tools are in this session, use
   `project_status`, then `inspect_module` for each module the question
   touches. When they are not, as in the session that installed s0ma, run,
   from `project_root`, `s0ma inspect --all` to list the modules, then
   `s0ma inspect <module> --format json` for each module the question
   touches. Say which part each fact comes from. If the model does not say,
   say that it does not.

9. **Close** as the page or skill that sent you here says. If it says
   nothing about a close, say:

   > Tell me what to change, or ask how any part works. Or tell me what you want to build.
