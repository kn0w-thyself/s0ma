# Releasing s0ma

The canonical runbook for cutting a release of the s0ma monorepo. It supersedes the pre-consolidation per-repo checklists (`packages/*/docs/release_checklist.md`, now pointers to this file).

The flow is automated end to end: one command cuts the version, and **pushing the `v<version>` tag is the release act** — it builds the wheels, records the GitHub Release, mirrors the wheels to R2, verifies what production actually serves, and publishes the packages to PyPI. Only the owner performs that push, and the PyPI step waits for the owner's approval.

## The versioning model (PRD INV-4, NFR-3)

- **Lockstep SemVer.** All four packages — `s0ma-lang-core`, `s0ma-lang-dsl`, `s0ma-lang-mcp`, `s0ma-lang-studi0` — share **one version**, recorded in one root [`CHANGELOG.md`](../CHANGELOG.md) (Keep-a-Changelog), released as **one annotated git tag** `v<version>`. The umbrella distribution `s0ma-lang` shares it too: it carries no code, and its manifest requires each of the four at exactly that version.
- Pre-1.0, minor versions may break with a changelog notice; post-1.0, SemVer is binding and breaking changes require a major bump plus migration tooling.
- The DSL **spec** version (`docs/s0ma-dsl-spec-v*.md`, pinned as `CURRENT_SPEC_VERSION` in `packages/s0ma-dsl/tests/test_doc_consistency.py`) and the **IR schema** version (`s0ma_dsl/ir/schema.py`) are deliberately decoupled from the distribution version — they move only when the language or IR itself changes.
- The core **spec** (`packages/s0ma-core/docs/s0ma-core-spec-v*.md`) is not decoupled: unlike the language spec, it states the runtime surface of the package that carries the version, so it is cut at the package's own version at every release. `test_current_spec_version_matches_package_version` in `packages/s0ma-core/tests/test_doc_consistency.py` enforces it, failing until `CURRENT_CORE_SPEC_VERSION` there equals `s0ma-lang-core`'s `project.version`.

## Before you cut

- You are on a release branch made from the tip of `main` (`git switch -c release-X.Y.Z`), because the cut lands there as [three commits](#the-three-commits-of-a-cut). The tree is clean, and the full gate is green: `uv run python scripts/check.py` (ruff, mypy, all four suites, selfhost/release integrity — including the wheel-license and cold-install checks — the INV-1 spelling guard, and the living-docs version-currency guard).
- Every user-facing change since the last release is captured in the root CHANGELOG's `## [Unreleased]` section. The package changelogs are frozen pre-monorepo history; never add to them.
- The five `packages/*/README.md` say what their PyPI pages should say. Each one becomes its package's page on PyPI, frozen into this version: a mistake found after the tag stays on that page until the next release. Their links are absolute for the same reason, and the `docs-links` stage still checks them against the tree.

## The three commits of a cut

A cut lands as three commits on its release branch, so that every gate reads a tree it can read. The reason is the channel rule. A tree composed with the tag (`--head-tag vX.Y.Z`) claims the `release` channel, and the gate's `docs-application` stage refuses that tree unless `S0MA_HEAD_TAG=vX.Y.Z` is stated ([step 5](#cut-a-release)). Ordinary CI (`ci.yml`) never states a tag, on purpose: it reads `main` and pull requests, and those trees claim `preview`. So a release-composed commit is red on ordinary CI by design, and the full matrix, Windows included, can only read a preview-composed one.

| Commit | What it holds | Gated | Then |
|---|---|---|---|
| **A**, prepare | the version everywhere, the three rebuilt builds, the changelog carved, the documentation composed plainly (identity lines read `X.Y.Z (preview)`) | plainly | push the branch and open a pull request; the full matrix reads A |
| **R**, cut | A, plus the tagged compose, its five mirrors and any golden that follows ([the loop](operations/docs-maintenance.md#the-loop), step 4) | with `S0MA_HEAD_TAG=vX.Y.Z` | nothing yet: R is never pushed as a branch head |
| **P**, reopen | R composed plainly again, so its tree is byte-identical to A's | plainly | push R and P together; ordinary CI runs once, on P |

**The tag names R.** It is the one commit whose documentation says `X.Y.Z` unlabelled, and the release workflow builds the wheels from it. **`main` ends at P**, by a fast-forward, so `main` never carries release-labelled documentation. After committing P, `git rev-parse <hash-of-A>^{tree} HEAD^{tree}` must print the same hash twice.

## Cut a release

1. **Dry-run the cut, read it, then write it.** Each command is given through `make` and, below it, as the script it runs, which works without `make`:

   ```bash
   make release-cut VERSION=X.Y.Z ARGS=--allow-branch     # dry run: prints the plan, writes nothing
   make release-cut VERSION=X.Y.Z ARGS="--allow-branch --write"

   bash scripts/release_cut.sh --version X.Y.Z --allow-branch
   bash scripts/release_cut.sh --version X.Y.Z --allow-branch --write
   ```

   [`scripts/release_cut.sh`](../scripts/release_cut.sh) preflights (clean tree; on `main` unless `--allow-branch`; the target strictly newer than the current lockstep version; `## [Unreleased]` non-empty; no `## [X.Y.Z]` section already in the changelog; the served changelog mirror in sync; `git` and `uv` present). A dry run reports blocked preflights and still prints the plan; `--write` refuses on any of them before touching a file. With `--write` it bumps `version = "…"` in all four `packages/*/pyproject.toml`, carves `## [Unreleased]` into `## [X.Y.Z] — <date>` (opening a fresh empty `## [Unreleased]` above it) in the root CHANGELOG **and** in the byte-identical served mirror `packages/s0ma-mcp/src/s0ma_mcp/_docs/CHANGELOG.md`, and refreshes the lockfile with `uv sync --all-packages`. It then **prints** the remaining steps and the commit/tag/push commands — it never commits, tags, pushes, or touches the network.

   That `uv sync --all-packages` is exact: it removes the optional extras from your environment, and the documentation build in step 4 refuses to compose without core's `api` extra. Put them back before you go on, the way CI installs them:

   ```bash
   uv sync --all-packages --all-extras
   ```

2. **Finish the version bump.** The cut bumps only the five manifests, and in the umbrella's (`packages/s0ma-lang/pyproject.toml`) the four exact pins beside its version line. The remaining sites, by hand:

   - the four `__version__` strings: `s0ma/`, `s0ma_dsl/`, `s0ma_mcp/`, `s0ma_studi0/` `__init__.py`
   - `packages/s0ma-studi0/s0ma_src/*.s0ma` → the `version:` module headers (every module in that directory carries one; s0ma-lang-mcp's `.s0ma` sources deliberately carry none)
   - `packages/s0ma-core/tests/test_phase3_capstone.py` → the `s0ma.__version__ == "<version>"` assertion
   - `packages/s0ma-core/docs/` → cut the core spec at `<version>`, as the failing `test_doc_consistency.py` message directs: copy the current spec to `s0ma-core-spec-v<version>.md` (the old file is never renamed), set its `**Version:**` line and update its contents for what changed (its §0 and §13 speak of the previous cut); banner the outgoing cut as historical, naming the new file; repoint the older banners at the new file (`test_historical_spec_is_bannered` checks the pre-monorepo cut's); bump `CURRENT_CORE_SPEC_VERSION`; repoint the two pages that link the current spec, `packages/s0ma-core/docs/architecture.md` and `packages/s0ma-core/docs/references/documentation_subsystem.md`; and in `docs/s0ma_src/`, move the catalog's `doc:normative/s0ma-core-spec-…` row to the new file, give the outgoing cut a `doc:historical/…` row, and record both in the ledger (`doc-classification.json` and the summary beside it)
   - `packages/s0ma-dsl/tests/test_docs_provider_diagnostics.py` → the `RELEASE = "<version>"` line. One test there composes this repository at that version and requires no finding, so a stale value fails the `s0ma-lang-dsl` suite with `DOC_VERSION_MISMATCH`. The other test modules that carry a `RELEASE` line use it as fixture data and do not move
   - version-bearing prose and examples in the root `README.md`: the lockstep line under **Packages**, plus the wheel filenames and the `gh release download` tag in **Install**'s owner-only route. It is the only living guide that pins the release version by hand — the five `packages/*/README.md` and `docs/walkthrough.md` carry no lockstep version of their own, and the gate below proves it
   - the Claude plugin, its marketplace entry and the Desktop extension state the version too, and one command moves all three: `uv run python scripts/sync_integrations.py --write`. Claude Code treats a plugin manifest's version as a pin: users get an update only when that field moves, so a cut that skips this ships a plugin claiming the previous release. The launcher states it once more, in the `LAUNCHER_VERSION` line of `integrations/launcher/s0ma_launch.py`: that is the version the launcher installs, so a cut that skips it ships a plugin that installs the previous release. The same command rewrites that line and keeps the launcher's two shipped copies byte-identical to `integrations/launcher/s0ma_launch.py`; the `integrations` gate stage refuses the cut if any of it is out of step.
   - review (do **not** blindly bump) the cross-package dependency floors: `s0ma-lang-dsl` requires `s0ma-lang-core >= …`; `s0ma-lang-mcp` requires `s0ma-lang-core[mcp] >= …` and `s0ma-lang-dsl >= …`; `s0ma-lang-studi0` requires `s0ma-lang-core >= …` and `s0ma-lang-dsl >= …`. Raise a floor only when the package actually needs the newer sibling.

   Then run the doc-currency check — `uv run python scripts/check_version_refs.py` (the `docs-version-currency` gate stage). It names every living doc still carrying an old version, each with a `file:line`: the root `README.md`, the `docs/*.md` guides, `AGENTS.md`, `CONTRIBUTING.md`, `editors/README.md`, and all five `packages/*/README.md`. Nothing in that set needs a hand check any more — a missed bump fails the gate, and a version that deliberately dates a past release (or sits on another axis, such as the DSL language spec) lives in the script's `ALLOWLIST` with its written justification. The same stage also asserts that every package under `packages/` is named in `CONTRIBUTING.md`'s workspace tree and `AGENTS.md`'s package map, so adding a package cannot leave it out of the toolchain as documented, and that the umbrella requires every other distribution at exactly the lockstep version.

3. **Rebuild the three committed builds** — the two self-hosted packages and the documentation application — so they record the new versions (module headers, `transpiler_version`, and in `docs/_built/` the files `build.s0ma.json` and `build.s0ma.pyi`), and leave the regenerated `_built/` trees in the commit. The commands are the ones `AGENTS.md` gives:

   ```bash
   uv run s0ma --project-root packages/s0ma-mcp build packages/s0ma-mcp --mode release --no-cache
   uv run s0ma --project-root packages/s0ma-studi0 build packages/s0ma-studi0 --no-cache
   uv run s0ma --project-root docs build docs --no-cache
   uv run s0ma --project-root docs docs render docs/s0ma_src --output-dir docs --mode release
   ```

   s0ma-lang-studi0 takes no `--mode`: its `pyproject.toml` sets `[tool.s0ma].mode = "strict"`, and the command reads it. The last line renders the documentation application's page, `docs/reference/documentation-application.md`, which the compose in step 4 reads.

4. **Compose the documentation and refresh its five mirrors.** The version bump and the rebuild above both change what the documentation build reads, so the snapshot has to be recomposed after them and before the wheels are built. Order matters here and the reason is in [The teaching-slice build order](#the-teaching-slice-build-order) below.

   ```bash
   uv run s0ma --project-root docs docs compose --output-dir docs
   cp docs/_generated/s0ma-docs-model.json \
      packages/s0ma-mcp/src/s0ma_mcp/_docs/s0ma-docs-model.json
   cp docs/_generated/core-teaching-slice.json \
      packages/s0ma-core/src/s0ma/_teaching/slice.json
   cp docs/_generated/s0ma-docs-model.json \
      packages/s0ma-dsl/src/s0ma_dsl/_docs_snapshot/s0ma-docs-model.json
   cp docs/reference/quick-reference-readable.md \
      packages/s0ma-mcp/src/s0ma_mcp/_docs/quick-reference-readable.md
   cp docs/_generated/quick-reference-machine.json \
      packages/s0ma-mcp/src/s0ma_mcp/_docs/quick-reference-machine.json
   ```

   The third copy is what `s0ma docs`, `docs list`, `docs show` and `docs search` read when there is no checkout, the last two are the quick reference the authoring server serves, and in commit R, the one the tag names, all five have to be copied from the **tagged** compose below, before the wheels are built; otherwise an installed reader is told a version this release is not. `selfhost-build` opens the built wheels and refuses any drift between them and this compose, and runs the four commands from a cold install.

   (The served `CHANGELOG.md` mirror `make release-cut` already wrote in step 1.)

   **The release-channel form.** The compose above is *told* nothing, so it composes the `preview` channel and every identity line it renders says `X.Y.Z (preview)`. To compose the release the tag will name, state the tag:

   ```bash
   uv run s0ma --project-root docs docs compose --output-dir docs --head-tag vX.Y.Z
   ```

   The tag is a **value**, never a lookup — nothing in the documentation build runs `git` — and the rule it feeds is the pure `channel_of` of architecture §13.2. Given the tag of the version being cut it composes `release`, so the manifest, every artifact row and every identity line say `X.Y.Z` unlabelled. Given anything else — a mistyped tag, last release's tag — it composes `preview` and says so on the line under `Composed …`; read that line, because a mistyped tag is a preview build that otherwise looks like a release cut. `s0ma docs check --output-dir docs --head-tag vX.Y.Z` asks the same question of what is already committed, and is how a cut proves the committed state *is* the release state before a wheel is built.

   **Which form to run: each, in its own commit.** Commits A and P compose plainly. Commit R, the one the tag names, composes with the tag. Outside a cut, the plain form is the only one: nothing is being cut and every tree is a preview. [The three commits of a cut](#the-three-commits-of-a-cut) says why.

5. **Run the full gate** after each compose: plainly for commits A and P, and stating the same tag for commit R:

   ```bash
   uv run python scripts/check.py                        # commits A and P
   S0MA_HEAD_TAG=vX.Y.Z uv run python scripts/check.py   # commit R
   ```

   All stages must pass (`selfhost-build` byte-verifies the committed builds, checks that the wheels carry the documentation this commit composed, and smoke-installs the wheels cold).

   The variable is how the tag reaches the `docs-application` stage, which composes the tree it gates and so has to compose in the channel the tree was composed in. It reads that channel from the committed `docs/_generated/docs-manifest.json` and follows it: after step 4's plain form it composes untagged and the variable is neither needed nor read; after the tagged form it requires the tag and **refuses the run without it**, naming the exact line to re-run. That refusal is the point — it is what makes a release-composed tree gate only where a release tag is stated, so `main` cannot carry release-labelled documentation that no tag ever cut. Nothing looks the tag up: it is stated here, on the [step 4](#cut-a-release) command line, and in the `check` job of the release workflow, and it is the same value in all three.

6. **Commit the cut, three times** — once after each gate, in the order of [The three commits of a cut](#the-three-commits-of-a-cut), with the messages the script prints. Push the branch after A, and again after P, which carries R with it:

   ```bash
   git add -A
   git commit -m "s0ma: release — prepare X.Y.Z (the version, the three builds, the documentation composed as preview)"
   git push -u origin release-X.Y.Z

   git add -A
   git commit -m "s0ma: release — cut X.Y.Z"

   git add -A
   git commit -m "s0ma: release — main returns to the preview channel after X.Y.Z"
   git rev-parse <hash-of-A>^{tree} HEAD^{tree}     # the same hash twice
   git push origin release-X.Y.Z
   ```

7. **☐ OWNER — tag and push. This is the release act.** Once CI is green on P, `main` moves to P by a fast-forward, and the tag names R by its hash:

   ```bash
   git push origin release-X.Y.Z:main
   git tag -a vX.Y.Z <hash-of-R> -m "s0ma X.Y.Z — <one-line summary>"
   git push origin vX.Y.Z
   ```

   `AGENTS.md`: "Never push a `v*` tag merely to test a release: the release workflow fires on pushed tags. Create/push only when the owner explicitly authorizes it." No agent creates or pushes a `v*` tag.

   The run ends at `publish-pypi`, which waits for your approval before anything reaches PyPI. Before the first release that publishes, do the one-time setup and add the first pending publisher, both under [PyPI](#pypi), and only then push the tag.

## What the tag push triggers

[`.github/workflows/release.yml`](../.github/workflows/release.yml) runs six jobs in order on every `v*` tag; each needs the ones before it.

1. **check**: the full `scripts/check.py` gate on Python 3.11/3.12/3.13, against the tagged commit.
2. **verify-docs-identity**: opens the wheels this tag would ship and requires the documentation inside them to be the documentation this commit composed: the embedded teaching slice's snapshot, the served `_docs` payload, the `s0ma-lang-dsl` wheel's packaged snapshot, and the version every identity line renders. It gates the job below, so a disagreement stops the tag before anything is published. Verification only — it builds wheels into a temporary directory, reads them, and uploads nothing. **Armed by a repository variable, not by merging:** see [The teaching-slice build order](#the-teaching-slice-build-order).
3. **release**: guards that the tag matches the lockstep version in all five pyprojects (INV-4), builds wheels + sdists (`uv build --all-packages`), asserts all five built at the tag version, extracts the `## [X.Y.Z]` CHANGELOG section (a missing section **fails** the release), hands the ten artifacts to the last job as a workflow artifact, and creates the GitHub Release with the same ten attached and that section as the notes. That release is the **record of what shipped** — the ten artifacts and this version's changelog section, kept together under the tag, so "what was in X.Y.Z" has one answer that survives the working tree. It is not an install route: s0ma is installed from PyPI, never from it.
4. **mirror-r2**: copies the four wheels to the hosted channel's storage. Without its secret it skips with a notice, and the release goes on.
5. **verify-served**: checks what the hosted channel serves. Without its secret it skips with a notice, and the release goes on.
6. **publish-pypi** uploads the ten artifacts to PyPI. It is last on purpose: a file on PyPI can never be replaced, so nothing goes there until the five jobs above are green. It builds nothing. It downloads the files the `release` job built, requires them to be exactly the wheels and sdists this version names, and requires them to be byte for byte the assets of the GitHub Release before it uploads one. It runs only in the public repository, signs in by identity so no token is stored, and waits in the `pypi` environment for the owner's approval. [PyPI](#pypi) below is the whole account, including what the first publication needs.

The hosted channel's release steps, its secrets and its rollback live in the control plane's own operating manual.

## ☐ OWNER: the first install from the package index, started by hand

Once `publish-pypi` is green and the five PyPI project pages show this version, start the `first-run` workflow by hand on the release's tag, with the release's version. On the repository's **Actions** tab, choose **first-run** in the list of workflows, then **Run workflow** on the right: pick the tag `vX.Y.Z` under "Use workflow from", type `X.Y.Z` as the version, and run it. From a terminal it is one line:

```bash
gh workflow run first-run.yml --ref vX.Y.Z -f version=X.Y.Z
```

Wait for its three `real-index` jobs, on Linux, macOS and Windows, to pass before you start the hand run below. It proves that the plugin at this tag, with uv, installs `s0ma-lang==X.Y.Z` from the public package index, and that the installed s0ma reports that version, serves its tools, makes, checks, builds and tests a new project, and walks the sample step by step; it does not prove anything a person sees in Claude, which is what the hand run is for.

## ☐ OWNER — the first run of the Claude plugin, by hand

The `first-run` workflow ([`.github/workflows/first-run.yml`](../.github/workflows/first-run.yml)) covers half of the plugin's first run on every pull request. On Linux, macOS and Windows, with uv absent and with uv present, it runs the session-start hook's command as Claude Code runs it, speaks MCP to the plugin's server command, and has a pinned Claude Code validate the plugin and report its server Connected in `claude --plugin-dir <plugin> mcp list`, both from `integrations/claude/plugin` and from the tree `scripts/export_claude_marketplace.py` writes. With uv it also installs s0ma from wheels built in the job and lists the real server's tools. It can also be started by hand after a release, as the section above says, and then installs that release from the public package index instead. It cannot prove the rest: no model runs, so no skill is ever followed; no hook fires inside a real session; Claude Code is never signed in; the Claude Desktop app is never opened; and nobody looks at what a person sees.

That half is this checklist. Run it after a release is cut and before the plugin is published anywhere, once per host: the Desktop app's Code tab and the terminal, each on macOS and on Windows.

**A clean account** is one where all of these hold:

- no `uv` on the `PATH`, and none in the places the launcher looks (`~/.local/bin`, `~/.cargo/bin`, `/opt/homebrew/bin` and `/usr/local/bin`; on Windows `%USERPROFILE%\.local\bin`, `%LOCALAPPDATA%\uv\bin`, `%USERPROFILE%\.cargo\bin` and `%ProgramFiles%\uv`);
- no `~/.s0ma` folder;
- no `s0ma` or `s0ma-mcp` command anywhere on the `PATH`;
- no s0ma plugin, marketplace or setting in `~/.claude`;
- Claude Code or the Claude Desktop app at its current version, and signed in;
- the network on.

**How the plugin reaches the clean account.** No catalog lists the plugin yet, so it comes from a folder. On your own account, in a checkout at the release's tag (`git worktree add ../s0ma-vX.Y.Z vX.Y.Z`, then `cd ../s0ma-vX.Y.Z` and `uv sync --all-packages --all-extras`), export it into a new folder the clean account can read, such as `/Users/Shared/s0ma-X.Y.Z` on macOS or `C:\Users\Public\s0ma-X.Y.Z` on Windows:

```bash
uv run python scripts/export_claude_marketplace.py --out /Users/Shared/s0ma-X.Y.Z
```

It exits 0 when it has exported; 1 when it refused and wrote nothing (uncommitted changes under `integrations/`, copies out of step, or an `--out` folder that is not empty or sits inside the repository); 2 on a usage mistake; and 3 when it exported but `claude plugin validate` rejected the result, in which case do not use that folder. When your `claude` is missing from the `PATH`, or older than 2.1.328, it says "Not checked" and prints the two `claude plugin validate` commands that are the check; run them yourself before going on. The publishing commands it prints at the end are not part of this checklist: it publishes nothing, and neither do you here. Then, in Claude on the clean account, add that folder as a marketplace and install the plugin from it, with the commands [the Claude guide](guides/claude-integration.md#what-the-next-release-holds) gives for installing from a folder:

```text
/plugin marketplace add <path to that folder>
/plugin install s0ma@kn0wthyself
```

Those two commands are for the terminal. The Desktop app's Code tab has no `/plugin` command: there, add the two settings entries that [the Claude guide](guides/claude-integration.md#in-the-code-tab-of-the-claude-desktop-app) shows, with the exported folder as the path, since it holds `.claude-plugin/marketplace.json` at its top. Then close the app and open it again. On Windows the settings file is `%USERPROFILE%\.claude\settings.json`, and every backslash in the path is doubled, as in `"C:\\Users\\Public\\s0ma-X.Y.Z"`.

**The steps**, and what to look for at each:

1. **Install the plugin** from that folder, as just described. No settings dialog opens and nothing asks you for anything.
2. **Start a first session.** No hook error and no failed server anywhere on screen. Asked what it knows about s0ma, Claude says s0ma is not set up here yet and names `/s0ma:start`. `/mcp` shows the s0ma server connected. Ask Claude to write a small text file here, in a folder that is not a s0ma project: no hook error appears beside the edit.
3. **Run `/s0ma:start`.** It finds neither uv nor s0ma and asks one question for both, in the words [the Claude guide](guides/claude-integration.md#your-first-conversation) quotes. One yes installs uv and then s0ma, with no restart and no second question, and one short line says what was installed.
4. **Say "show me".** In order:
   - Claude says in two sentences what s0ma is. A new folder appears inside the session's folder, made by `s0ma new project --sample --step 0`, with nothing built in it.
   - studi0 opens on that folder before anything is built, beside the chat in the Desktop app's Code tab or as a link in the terminal, and its page says nothing is built yet. Claude does not pass on studi0's warning about the missing bootstrap file.
   - After each step Claude says one `Step N of M: ...` line, the same `line` that `s0ma new project <folder> --sample --step N --format json` prints, and stops until you answer. studi0 shows that step's parts without a reload. Say "next" once, then "finish": the rest is built in one go.
   - After the last step `s0ma check` and `s0ma build .` run. The "That's the whole ..." sentence gives a step count and a part count that match the JSON's `step.of` and the sum of the Components column `s0ma inspect --all` prints in that folder, and it says all checks pass only when neither command printed an error or a warning.
   - Ask the example question it offers. The answer names the parts it comes from and agrees with what `s0ma inspect <module>` shows for them. Claude does not open the `.s0ma` sources or the build folder to answer.
   - Run `/s0ma:start` again in the same folder and say "show me". Claude says the sample is already there, at its step, and picks up from there without building anything again.

   No hook error appears beside any edit it makes in the s0ma project. Then ask Claude to change a file under the project's build folder directly: no file under that folder changes, and Claude says the change belongs in the `.s0ma` source.
5. **studi0 is shown without asking.** In the Desktop app's Code tab it opens beside the chat; in the terminal Claude gives its address as a link, and the page loads the project's graph. Claude ends by saying what you can ask next.
6. **Set a preference by saying so**: "always show studi0". Claude answers in one sentence, and `s0ma-launch prefs` then reports studi0 `always`. A new session afterwards shows you no line about s0ma at all, though Claude is told, out of your sight, that s0ma is there and how you want it used.
7. **Turn s0ma off for the project**: "turn s0ma off here". Claude answers that s0ma is off in this project and names the one file it added, `.s0ma/preferences.json`. A new session in that folder says nothing about s0ma.
8. **Remove s0ma** by following [Removing s0ma](uninstall.md). On the Desktop app route, also remove the two entries you added to the settings file, since they count as a s0ma setting in `~/.claude`. Afterwards none of the clean-account conditions above is broken, except that uv stays if you mean to keep it.

**On Windows without Git for Windows**, the session line and the edit checks say nothing, and no hook error appears.

**On Windows in the Desktop app**, confirm that the install at step 3 succeeds. In 0.23.0 it failed there: uv downloaded the newest Python there was, which s0ma is not tested on, and inside a packaged app the writes to uv's own Python folder were redirected, after which every `s0ma-launch` command failed. The launcher now asks uv for a Python s0ma supports and keeps it in `python` under s0ma's home. Afterwards `s0ma-launch status` answers, and `%USERPROFILE%\.s0ma\python` holds a Python from 3.11 to 3.13.

Write down the host, the system, the Claude version and the s0ma version for each pass, and stop the publication at the first step that does not look as described.

## ☐ OWNER — the first run from the pasted line, by hand

The [quick start](quick-start.md) has a person paste one line into Claude, and Claude follows [`docs/setup.md`](setup.md): it installs uv and s0ma with `uv tool install s0ma-lang`, then asks what the person wants to do, in the same session and with no plugin. No workflow runs a model, so nothing but this checklist proves that route. Run it after the release is on PyPI, once per host, the Desktop app's Code tab and the terminal, each on macOS and on Windows. Start each pass from a clean account as the section above defines it. No plugin is installed at any point.

**The steps**, and what to look for at each:

1. **Paste the quick start's line**, word for word, into a new session in an empty folder. No system dialog appears, such as the one macOS opens for its command line developer tools, and Claude does not ask how to get Python.
2. **Consent and install.** Claude says in one sentence what it will install and where, then installs uv and s0ma with no second question.
3. **The version.** `s0ma --version` answers with this release's version.
4. **The question.** Claude asks, word for word: "s0ma is ready. Do you want to 1) walk through the support-agent demo, 2) sketch a new s0ma project, or 3) evaluate an existing project for s0ma?"
5. **Each of the three choices** behaves as `docs/setup.md` says. Take a pass for each, or answer the question again in the same session.
   - **The demo**: the same observable checks as the bullets under the plugin section's step 4, "Say "show me"", apart from the two sentences about what s0ma is and the run of `/s0ma:start` again. The checks on hooks and on edits under the build folder are the plugin's and do not apply. Claude passes `--step` from the first command: the sample is never built in one go before you say "finish".
   - **A new project**: Claude asks one question, names a new folder inside the session's folder, and `s0ma check` and `s0ma build .` pass there. studi0 shows it.
   - **Evaluating**: Claude asks which folder and runs `s0ma adopt scan` there. `git status` in that folder shows no change afterwards. Claude does not run `s0ma adopt init` unasked.
6. **A second session.** Quit Claude, start a new session, and ask it to run `s0ma --version`: `s0ma` is still found. The sample folder is where Claude said it was, not in a temporary folder.
7. **Remove it** with `uv tool uninstall s0ma-lang`. Afterwards the clean-account conditions hold again, except that uv stays.

Write down the host, the system, the Claude version and the s0ma version for each pass. The pasted line is not published anywhere until this passes.

**Once, after the first release that carries `s0ma walkthrough`.** When that release is on PyPI and this run passes on it, take out of `docs/setup.md` what it keeps for an older s0ma: in its step 3, the paragraph that starts "If the installed s0ma has no `walkthrough` command", with the question under it and the two sentences after that question, and the whole section "1) The support-agent demo". The walkthrough's demo makes the same checks that section makes, so nothing is lost with it, and the tests that hold the section, in `packages/s0ma-dsl/tests/test_docs_quick_start.py`, go with it. The s0ma that page installs has the command from then on, and the walkthrough asks the question itself.

## ☐ OWNER: publish the plugin to the catalog

Once the hand run above passes on the release's tag, publish that release's plugin to the public catalog, `kn0w-thyself/claude-plugins`, with the `publish-catalog` workflow ([`.github/workflows/publish-catalog.yml`](../.github/workflows/publish-catalog.yml)). Start it from `main`, with the tag as its input: older tags do not hold the workflow, and it checks out the tag itself. On the repository's **Actions** tab, choose **publish-catalog** in the list of workflows, then **Run workflow** on the right: leave `main` under "Use workflow from", type `vX.Y.Z` as the tag, and run it. From a terminal it is one line:

```bash
gh workflow run publish-catalog.yml --ref main -f tag=vX.Y.Z
```

Its `export` job exports the catalog tree at the tag with `scripts/export_claude_marketplace.py`, has the Claude Code that `first-run` pins validate it, and refuses a tag s0ma does not have, a plugin version that is not the tag's, a tag the catalog already has, and a version lower than the catalog's. Its log shows what the publish would change in the catalog. The `publish` job then waits in the `catalog` environment: read that log, and approve the run there. It commits the export to the catalog's `main` as one commit, tags it `vX.Y.Z`, pushes both, and prints the catalog's plugin version and tag as it reads them back. Check both yourself afterwards; the version should be `X.Y.Z` and the tag should be listed:

```bash
gh api -H "Accept: application/vnd.github.raw+json" repos/kn0w-thyself/claude-plugins/contents/plugins/s0ma/.claude-plugin/plugin.json | grep '"version"'
git ls-remote --tags https://github.com/kn0w-thyself/claude-plugins.git vX.Y.Z
```

**One-time setup, before the first run.** The workflow pushes with a deploy key, not with this repository's token. The organization has to allow deploy keys before one can be added: GitHub sets new organizations to disallow them, and while the setting is off `gh repo deploy-key add` fails with `Deploy keys are disabled for this repository`. In the `kn0w-thyself` organization's Settings, under **Member privileges** in the "Access" section, set "Deploy keys" to **Enabled** and save; `gh api orgs/kn0w-thyself --jq .deploy_keys_enabled_for_repositories` then prints `true`. Leave it on afterwards: turning it off disables the deploy keys already in the organization's repositories, and the workflow can no longer push. On `kn0w-thyself/claude-plugins`, add a deploy key with write access. In this repository, create an environment named exactly `catalog`, add yourself as its required reviewer (leave "Prevent self-review" off, since you start the run and approve it), and store the key's private half there as the environment secret `CATALOG_DEPLOY_KEY`. Create the environment before the first run: GitHub creates a missing environment the first time a job names it, with no reviewer on it. Without the secret the `publish` job stops at its first step and pushes nothing.

## The teaching-slice build order

A wheel makes claims about a documentation build. This section is how the release makes those claims true, and how it proves it did.

### What ships, and why the order matters

Three of the four wheels carry documentation as package data. `s0ma-lang-core` carries its teaching content as one data file — `packages/s0ma-core/src/s0ma/_teaching/slice.json`; `s0ma-lang-mcp` carries the composed snapshot plus nine mirrored documents under `src/s0ma_mcp/_docs/`; and `s0ma-lang-dsl` carries the same composed snapshot at `src/s0ma_dsl/_docs_snapshot/s0ma-docs-model.json`, which is what the four `s0ma docs` commands read on a machine with no checkout. None of those files is written by hand: the documentation application renders the artifacts into [`docs/_generated/`](_generated/) and the packaged copies are byte-identical mirrors, and the nine are copies of documents the catalog names. Every one of them is stamped, directly or through the snapshot, with the release version, the build channel and the snapshot hash of the documentation build it came from — and every answer those wheels serve quotes that stamp back.

So the order is not a preference. Step 4 of *Cut a release* sits where it does because of what each step reads:

1. **Bump the version** (steps 1–2). Nothing composes yet: the manifests are what the documentation build will read the product version out of.
2. **Rebuild the three committed builds** (step 3). This has to come *before* the compose, not after: the documentation build reads `s0ma_mcp.create_server` and `s0ma_mcp.get_self_registry` from the built module, and the documentation application's rendered page, so composing first would describe the previous build. Neither self-hosted build reads a mirror, so there is no loop in the other direction.
3. **Compose, then refresh the five mirrors** (step 4). The snapshot the slice is stamped with now names the release being cut and not the one before it.
4. **Build the wheels.** After the mirrors are refreshed, so the packaged slice inside `s0ma-lang-core`, the `_docs` payload inside `s0ma-lang-mcp` and the packaged snapshot inside `s0ma-lang-dsl` are the ones this release composed. A wheel built before the refresh ships the previous release's teaching content, stamped with the previous release's snapshot, and nothing downstream can tell.
5. **Verify against the manifest.** The check below, which is what makes steps 1–4 more than a convention.

### The circularity this ordering avoids

The obvious arrangement — verify the wheels, then compose the documentation that describes them — cannot work, because the documentation build reads the packages it describes and the wheels carry files the documentation build produces. Composing first and verifying last cuts the loop in the one place it can be cut: the snapshot is a fact about the *source tree at the release commit*, the wheels are built from that same tree, and the verification compares two records of one commit rather than asking either artifact to describe the other.

### The check, and where it runs

[`scripts/wheel_smoke.py`](../scripts/wheel_smoke.py) builds the wheels, opens them, and holds what they carry against [`docs/_generated/docs-manifest.json`](_generated/docs-manifest.json) — the documentation build's own identity document. Four assertions:

| What is checked | Against which manifest field |
|---|---|
| The `s0ma-lang-core` wheel's `s0ma/_teaching/slice.json` is the artifact this build rendered, and names this build's snapshot | `artifacts[…core-teaching-slice.json].content_hash`, then `snapshot_hash` |
| The `s0ma-lang-mcp` wheel's `s0ma_mcp/_docs/` payload is the cataloged sources, byte for byte | `artifacts[…s0ma-docs-model.json].content_hash` for the snapshot; `source_hashes[].sha256` for each mirror whose source the build reads; byte equality with the cataloged source plus catalog membership in the wheel's own snapshot for the rest |
| The `s0ma-lang-dsl` wheel's `s0ma_dsl/_docs_snapshot/s0ma-docs-model.json` is that same composed snapshot, and byte-identical to the `s0ma-lang-mcp` wheel's copy of it | `artifacts[…s0ma-docs-model.json].content_hash`, then the two wheels against each other |
| Every wheel is at this release's version, no artifact row comes from another build, and the identity lines render this build's version the way a reader must meet it | `product_version`, then every artifact's `release_version` / `build_channel` |

The cold-install half of the same stage then runs `s0ma docs`, `docs list`, `docs show` and `docs search` from outside any checkout and requires each to answer, with `(installed)` and this build's snapshot digest on its first line. That is not decoration: those four commands shipped unable to answer at all for four releases, because the snapshot went into the `s0ma-lang-mcp` wheel and the `s0ma-lang-dsl` wheel got none, and nothing ever ran them anywhere but in a checkout.

It runs **locally on every gate run**, inside `scripts/check.py`'s `selfhost-build` stage — so an unrefreshed mirror is caught in ordinary development, not at a tag. To run it alone:

```bash
uv run python scripts/wheel_smoke.py --docs-identity-only
```

The same command, with the tag passed as a value, is what the `verify-docs-identity` job runs on a tagged commit. The tag is an argument and never something the check looks up: the channel rule is a pure function of the version and the tag, which is what makes the release case provable from a fixture instead of from a tag somebody has to cut first.

### ☐ OWNER — arming the release gate

The job is in the workflow and **is armed by a repository variable, not by merging**: it enforces only where that variable is `on`. The repository these releases are cut from has had it on since 2026-10-04, ahead of the first release composed with `--head-tag`. A new copy of the repository starts unarmed, because arming is a decision, not a consequence. Two things, in order:

1. **The prerequisite.** It exists. `s0ma docs compose --output-dir docs --head-tag vX.Y.Z` states the tag as a value and composes the `release` channel through the pure rule, so the release cut at [step 4](#cut-a-release) produces a manifest, artifact rows and identity lines that say `X.Y.Z` rather than `X.Y.Z (preview)` — which is what this check requires and what it used to have no way of getting. `s0ma docs check --output-dir docs --head-tag vX.Y.Z` proves the committed tree already *is* that release, before any wheel is built. The other half of that sentence is closed too: the `docs-application` stage of `scripts/check.py` no longer composes untagged regardless — it reads the channel the committed manifest claims and follows it, so a release-composed tree gates green where the tag is stated (`S0MA_HEAD_TAG=vX.Y.Z`, [step 5](#cut-a-release)) and is refused where it is not. The `check` job in [`release.yml`](../.github/workflows/release.yml) states `github.ref_name`, so the tag push carries it too; `ci.yml` states nothing, which is correct — trees on `main` claim `preview` and compose untagged, exactly as they always have. Nothing is left in this prerequisite. The committed tree here is preview-composed because it is not a release; a cut makes one commit, R, a release at step 4, and `main` ends on the preview-composed P.
2. **The action.** Set the repository variable `S0MA_DOCS_IDENTITY_GATE` to `on` (Settings → Secrets and variables → Actions → **Variables**, the same page as the repository's secrets). Unsetting it disarms the gate again. While it is unset the job still runs and passes, with a `::notice` saying that nothing checked what documentation the wheels carry, the same shape as the R2 and served-release gates, and for the same reason: a job that skips takes everything downstream with it, including the release.

One decision is still open and is deliberately not taken here: whether the compose-and-mirror step belongs in `make release-cut` (which today writes only version bumps and the changelog carve) or stays a named step somebody runs. Automating it would mean the cut script writes into two package trees, which no other step of it does.

## PyPI

All four packages are published to PyPI, as `s0ma-lang-core`, `s0ma-lang-dsl`, `s0ma-lang-mcp` and `s0ma-lang-studi0`, and so is the umbrella distribution `s0ma-lang` (PRD NFR-8). The umbrella, in `packages/s0ma-lang`, carries no code: it requires each of the four at exactly its own version, so `pip install s0ma-lang==X.Y.Z` installs the four as they were released together. That makes five projects on PyPI. Publication is the last job of the release workflow, `publish-pypi`, and it follows three rules.

- **Only the public repository publishes.** Nothing built from the private source tree is ever published: the documentation snapshot inside a wheel built there lists private planning documents by title, and only the public export strips them. The job carries the guard `github.repository == 'kn0w-thyself/s0ma'` and is skipped anywhere else.
- **One build, three destinations.** The job never builds. It uploads the files the `release` job built and attached to the GitHub Release, and it compares the two byte for byte first. The R2 mirror, which carries the four wheels and not the umbrella, is built from the same commit by the same pinned `uv`, the build is reproducible, and `verify-served` compares what production serves with a build of its own on every release.
- **No stored secret.** The job proves its identity to PyPI (trusted publishing) and gets a token that lasts fifteen minutes. There is no PyPI token in this repository and none to rotate. The identity PyPI trusts is three things together: this repository, the workflow file name `release.yml`, and the environment name `pypi`. Renaming any of the three breaks publication until the publisher is changed on PyPI to match.

### What cannot be undone

A file on PyPI can never be replaced, and a version number used there is used for good, even if the release is later deleted. So a bad release is fixed by cutting the next patch version, never by re-uploading. If a published version must not be installed, **yank** it on its PyPI project page: it stays downloadable for anyone who pins it and is skipped by everyone else. A name is held only by publishing under it; nothing reserves one in advance.

The four releases the public repository cut before publication was switched on are not on PyPI and are not going to be: their files carry the former distribution names, which PyPI refuses. The changelog entry for the first published version names them.

### ☐ OWNER: one-time setup

No agent can do these, and the first publishing tag must not be pushed before both exist. The second matters most: GitHub creates a missing environment the first time a job names it, with no reviewer on it, so a tag pushed early would reach PyPI without waiting for anyone.

1. **A PyPI account.** Register at <https://pypi.org/account/register/>, verify the email address (a pending publisher cannot be added without a verified one), and turn on two-factor sign-in. Keep the recovery codes somewhere that is not this machine.
2. **The `pypi` environment in this repository.** Settings → Environments → New environment, named exactly `pypi`. On it:
   - **Required reviewers:** add yourself. This is the review the release waits for: the job stops at the environment until a reviewer approves it, and it fails if nobody does within 30 days. Leave "Prevent self-review" off, because the person who pushes the tag is the person who approves.
   - **Deployment branches and tags:** choose "Selected branches and tags" and add the tag rule `v*`, so nothing but a release tag can reach the environment.
   - No environment secrets. There is nothing to store.

### ☐ OWNER: the first publication, one project at a time

PyPI creates a new project from a **pending publisher**: a note on your account saying which repository, workflow and environment may create which project name. Two PyPI rules shape the first publication, and both are in PyPI's own source (`warehouse`, read 2026-11-18):

- PyPI holds **one** pending publisher at a time for a given repository, workflow and environment, whatever project it names. A second one for `kn0w-thyself/s0ma`, `release.yml`, `pypi` is refused with "already been registered for a different project name" until the first has been used.
- One run of the job turns one pending publisher into one project.

So the five projects are created in five rounds, in dependency order, the umbrella last. `publish-pypi` is written for this: it uploads one distribution at a time, a dependency before its dependents, stops at the first project it may not publish and names it, and on a re-run skips every file PyPI already holds.

1. **Before pushing the tag**, add the pending publisher for the first project at <https://pypi.org/manage/account/publishing/> (the GitHub tab):

   | Field | Value |
   |---|---|
   | PyPI Project Name | `s0ma-lang-core` |
   | Owner | `kn0w-thyself` |
   | Repository name | `s0ma` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

2. **Push the tag** ([step 7](#cut-a-release)). When the run reaches `publish-pypi` it asks for review: approve it. The job publishes `s0ma-lang-core`, then fails at `s0ma-lang-dsl` with an error that names it. Recognize PyPI's refusal by its first sentence, "Non-user identities cannot create new projects". PyPI goes on to suggest that the project name was misspelled and to point at its trusted-publisher troubleshooting page, but in this procedure the cause is simpler: the next project's pending publisher has not been added yet. Each of the four refusals on 2026-11-19 came with `400 Bad Request`, but the status is PyPI's to change, so go by the message. That failure is expected in this round.
3. **Add the next pending publisher**: the same form, the same four values, and `s0ma-lang-dsl` as the project name. PyPI accepts it now because the first one was used up when the project was created.
4. **Re-run the job**: on the run's page, "Re-run failed jobs", then approve it again. It skips the files already on PyPI, publishes `s0ma-lang-dsl`, and stops at the next project.
5. **Repeat steps 3 and 4** for `s0ma-lang-mcp`, then `s0ma-lang-studi0`, then `s0ma-lang`. The fifth run is green.
6. **Check the result.** Each of the five project pages shows this version, and each project's Settings → Publishing lists the `release.yml` publisher. No pending publisher is left on the account.

Between rounds the index is consistent: everything already published can be installed, because nothing is uploaded before what it depends on. That is why the umbrella is last: `pip install s0ma-lang` cannot resolve until the four it requires are there. A re-run uses the files the first attempt built, kept as the run's `release-dist` artifact for the repository's retention period (90 days unless it was changed), so there is no hurry between rounds and nothing is ever rebuilt.

A distribution added later goes through the same round once: add its pending publisher before the tag that first builds it, and add its wheel stem to the `DISTRIBUTIONS` line of the job, after everything it depends on.

### Every release after the first

Nothing to prepare. Push the tag, and approve `publish-pypi` when the run asks. The one publisher covers every project created through it, so all five upload in a single run.

### If a publication stops part-way

Read the error: it names the distribution the job stopped at. Fix the cause, then "Re-run failed jobs". Files PyPI already holds with the same hash are skipped, so a re-run can only add what is missing. If PyPI holds a file of the same name with different bytes, the job fails and nothing is overwritten; that cannot happen from this workflow, which uploads one build, and it means someone published by hand.
