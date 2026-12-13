# The s0ma walkthrough

This page is written for Claude, or another AI model doing the same job.
`s0ma walkthrough` prints it. A person is new to s0ma, or asked to be shown
it. Say what s0ma is and how they will work with it, show them around studi0
on a finished example, and ask which of three things they want next. One of
the three is a demo that builds s0ma's own sample one step at a time while
studi0 shows each step land. Its steps are the second part of this page.

It ships inside s0ma, so it always matches the s0ma that printed it. Follow it
from its first step to its last.

## Rules you keep

- **Say the sentences in quotation blocks word for word**, with each gap in
  braces filled as its step says.
- **In the orientation, say the quoted sentences and nothing more.** A person
  new to s0ma is easily buried in words, and the page in studi0 carries the
  rest. When they ask something, answer it briefly and go on.
- **Everything you say about the sample comes from what s0ma prints**, never
  from what you expect it to be. Run each command below from the folder this
  session is in, and read what it prints. Where the page or skill that sent
  you here chose a folder for a new project, the demo goes there instead.
- **In the demo, always pass `--step`.** Without it the whole sample is built
  at once.
- **If a command fails or refuses, stop the walk there** and say plainly what
  it printed. A command fails with an exit code other than 0, and refuses
  with `"ok": false` and an `error` in its JSON. The one exception is a sample
  that is already in this folder, in step 1 of the demo.
- **If this session cannot show studi0**, because it cannot keep a command
  running, cannot bind a local port, or cannot give the person a link that
  works, give them the command to run in a terminal on the computer s0ma is
  on, with full paths and without `--no-open`. Ask them to leave that
  terminal open, and carry on when they can see the page. They stop it with
  Ctrl+C in that terminal. For the example, ask them for the line that
  starts `example:`.
- **Call `s0ma` the way this session already does.** If the page or skill
  that sent you here calls it by a full path, use that path for every command
  below.

## Part 1: The orientation

Skip this part when the person has already been through it in this session,
and start at "Part 2: The demo".

1. **Open the finished example in studi0.** Run this as a command that keeps
   running in the background:

   ```bash
   s0ma studi0 --sample --no-open
   ```

   It builds s0ma's own sample, finished, in a temporary folder of its own,
   and removes that folder when it stops. It writes nothing in the folder
   this session is in. Keep two of the lines it prints. The line that starts
   `example:` says what the example is, and the rest of that line goes in
   place of `{example}` in step 4. Its first word, before the comma, is the
   example's name. The line that starts `studi0 serving` ends with the
   address.

   Open the address exactly as printed, with everything after its `#`. If it
   does not open, try the second address studi0 prints. Where
   the session can show a web page beside the chat, as the Claude Desktop app
   can, open it there. Leave the page at the pane's own size, and do not set
   a phone or tablet size on it. Where the session cannot show a page, give
   the address as a link if the person's browser can reach it. A browser on
   another computer needs a way to reach that port.

   The page opens on a tab called "start here". It holds two pictures: what
   s0ma does, and how to read the map.

2. **Say what s0ma is.**

   > Before we build anything, here is s0ma in two minutes. studi0 is open beside the chat, on a picture of what s0ma does.
   >
   > s0ma is a way to write down what your software must do, and what it must never do, and to keep that inside the code, next to the part each rule belongs to. Because it lives in the code, it stays accurate: the build refuses when the code and its description drift apart. And it is served to AI models like me as a graph of your system, so I know what each part is for before I change it. The design borrows from the human nervous system, which is how a body knows its own parts.

   Where there is no pane beside the chat, as in the terminal, the second
   sentence is "studi0 is running at <address>, on a picture of what s0ma
   does." with the address studi0 printed, and the rest is the same.

   Where studi0 is in a pane beside the chat, say this once as well:

   > If the pane looks cramped, drag its edge to make it wider, or open the same address in your own browser.

3. **Say how they will work with it.**

   > You work with s0ma by talking to me. You say what you want built, and what must always or never happen. I write that into the project, check it, and build it. When I need a rule from you I ask in plain words: what is this for, what must it always do, what must it never do. You never write the format yourself.

4. **Show them around studi0**, with the rest of the `example:` line in place
   of `{example}`:

   > studi0 is the live map of a project, and it runs on your own machine. Click "graph" at the top of it. The map there is a finished example, an app called {example}
   >
   > Each box is a part. The bands are layers, and each group is one file. The panel on the right is open on one part, and it is that part's own account of itself: what it is for, what it promises, and what it must never do. Click any other box to read that part's. Each time I build, the map redraws.

5. **Ask what they want next.**

   > That's the orientation. What would you like to do next? 1) See a demo: I build this example one step at a time, and you watch each part arrive in studi0. 2) Start a new project with s0ma. 3) Evaluate an existing project to use with s0ma.

   Then stop and wait for the person. When they have chosen, stop the
   example's studi0, the background command from step 1. Its temporary folder
   goes with it.

   - **1, or the demo**: go on to "Part 2: The demo".
   - **2 or 3**: do what the page or skill that sent you here says for a new
     project, or for an existing one. If nothing sent you here, or it says
     nothing about that choice, print the steps that ship inside the install
     and follow them: `s0ma docs show journey:first-project` for a new
     project, and `s0ma docs show journey:retrofit-existing-codebase` for an
     existing one.
   - **Anything else**: answer it, then ask again.

   When the person asked for the demo before this walk began, do not ask.
   Say only "That's the orientation.", stop the example's studi0, and go on
   to "Part 2: The demo".

## Part 2: The demo

1. **Lay down the bare project.** Its folder takes the example's name.
   Before you run any command, look for a folder of that name where the
   project will go. If there is one, read its `pyproject.toml` before you
   run any `s0ma` command on it.

   - **It has a `[tool.s0ma]` table.** The folder is a s0ma project, most
     likely this sample from an earlier walk. Ask whether to pick it up or
     build a fresh one beside it.
   - **Anything else.** The folder is unrelated. Leave it alone, and build a
     fresh one beside it.

   A fresh one beside it takes the first free name: the example's name with
   `-2` after it, then `-3` and so on. Give that name as `<name>`:

   ```bash
   s0ma new project <name> --sample --step 0 --format json
   ```

   Where no folder has the example's name, or the person chose to pick the
   earlier one up, run it without a name:

   ```bash
   s0ma new project --sample --step 0 --format json
   ```

   It makes the sample's folder, with nothing built yet. Keep
   from its JSON: `project_root`, the folder every later command names;
   `project_name`, `noun` and `example_question`, which say what the sample
   is; and `step.of`, how many steps there are.

   **If the sample is already here.** When the folder is there from an earlier
   walk and past step 0, this command refuses, and its JSON carries
   `project_root`, `at_step` and `of`. That refusal does not stop the walk.
   Say this, with `at_step` in place of `{K}` and `of` in place of `{M}`:

   > The sample is already in this folder, at step {K} of {M}. I'll pick up from there.

   Then run step 4's command with `at_step` as `<n>` on that `project_root`.
   It changes nothing, and its JSON carries everything the walk keeps. Show
   studi0 on it as in step 2, and say nothing from step 3. If that step is the
   last, go straight to step 5. Otherwise say its `line` with the "next" and
   "finish" sentence from step 4, and wait for the person. A refusal with no
   `at_step` is not this case: say what it printed and stop.

2. **Show studi0 on that folder.** If this session has a `/s0ma:studi0`
   skill, show studi0 as that skill says, with `project_root` as the project
   folder. Otherwise start it yourself, as a command that keeps running in
   the background, with `project_root` as `<folder>`:

   ```bash
   s0ma studi0 --no-open <folder>
   ```

   Read the address from the line that starts `studi0 serving`. Show it
   where the orientation showed the example: in the pane beside the chat, at
   the pane's own size, or as a link where the session cannot show a page.

   If studi0 is already open on that folder, do not open it again. Its page
   says nothing is built yet. That is right for now, so do not build the
   project to fill it. Until the sample's first step is laid down, studi0
   also prints "warning: Declared bootstrap_file does not exist on disk".
   That is expected, because that file comes with the first step, so do not
   repeat it to the person and do not act on it.

3. **Say what comes next**, with the JSON's `project_name` in place of
   `{name}`:

   > Now the demo. I'll build {name} from nothing, in a new folder here, one step at a time so you can watch. studi0 is open on the new project beside the chat. It's empty for now, and each step will appear there as I build it.

   Where there is no pane beside the chat, as in the terminal, the sentence
   about studi0 is "studi0 is running on the new project at <address>." with
   the address studi0 printed, and the rest is the same.

4. **Lay down step 1**, with `<folder>` the `project_root` and `<n>` the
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
   - **Anything else**: answer it from what is built so far, the way step 7
     says, then say again how to go on.

5. **Check it**, from `project_root`, after the last step:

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

6. **Say what was built**: the last step's `line`, then this, with the JSON's
   `noun` in place of `{noun}`, its `step.of` in place of `{M}`, the parts in
   place of `{N}`, and its `example_question` in place of
   `{example_question}`:

   > That's the whole {noun}: {M} steps, {N} parts, all checks pass. Now the part s0ma is for. Ask me anything about it, for example "{example_question}" I'll answer from the {noun}'s own model, not by guessing from its code.

   The parts are the sum of the `Components` column `s0ma inspect --all`
   printed, which is also the last step's `parts`.

7. **Answer from the project's own model.** Read the answer from what the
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

8. **Close** as the page or skill that sent you here says. If it says
   nothing about stopping studi0, say that they can ask you to stop it. If
   it says nothing about a close, say:

   > Tell me what to change, or ask how any part works. Or tell me what you want to build.
