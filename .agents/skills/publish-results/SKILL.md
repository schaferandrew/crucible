---
name: publish-results
description: Publish Crucible results to crucible-dashboard from this machine or a removable drive's format-3 bundle. Use when asked to publish, upload, or update Crucible results on the site.
---

# Publish Crucible results

`schaferandrew/crucible-dashboard` owns the format-3 results bundle in `bundle/`, including
`bundle/outputs/`. The dashboard generates its site data from that bundle on every deploy.

Three ways in, all writing to that one bundle:

- **Machine → USB.** Use the [sync-runs-usb skill](../sync-runs-usb/SKILL.md).
- **Machine → dashboard.** `crucible publish --to "$BUNDLE"`.
- **USB → dashboard.** `crucible publish --import-from "$USB" --to "$BUNDLE"` (one command, below).

**Never copy records with `cp`, Finder or drag-and-drop.** On macOS every such copy also writes an
AppleDouble sidecar (`._<name>`), which `--check` then parses as a record and fails the whole bundle.
`publish --to` and `publish --import-from` are the only ways records go into a bundle: both only add,
validate every record against its schema, and never rewrite one already published.

## Set up a results worktree

Fetch `origin/main` in the dashboard checkout. Create a feature branch and a worktree so the
current checkout stays available. Run the commands using absolute paths when switching repositories.

```bash
DASHBOARD=/absolute/path/to/crucible-dashboard
PREVIEW="$DASHBOARD-publish-$(date +%Y%m%d)"
git -C "$DASHBOARD" fetch origin main
git -C "$DASHBOARD" worktree add -b "publish-results-$(date +%Y%m%d)" "$PREVIEW" origin/main
BUNDLE="$PREVIEW/bundle"
```

Date the branch: a plain `publish-results` almost always exists from an earlier publish, and pushing
to it either fails (behind its remote) or mixes two publishes into one PR. If the worktree path
already exists, remove it first (`git -C "$DASHBOARD" worktree remove "$PREVIEW"`) rather than
publishing into a stale checkout.

## USB → dashboard

`$USB` is the resolved `crucible-results/` folder (a volume root means `"$VOLUME/crucible-results"`).

1. Validate both sides. Stop and report on a nonzero exit.

   ```bash
   uv run crucible publish --check "$USB"
   uv run crucible publish --check "$BUNDLE"
   ```

   Report warnings, they aren't failures: runs published before records were hashed can't be
   verified, and a `model.base` with no maker needs an entry in the bundle's `corrections.json`
   (never an edit to a run). A `corrections.yaml has N entries corrections.json lacks` warning means
   this checkout knows corrections the site doesn't: a publish appends them, and the reverse (entries
   only the bundle has) is normal and is not reported.

   A wall of `._*` "not valid JSON" errors is copy junk, not corruption: `find "$USB" -name '._*' -delete`,
   then check again. A zero-byte record is a copy that was cut short — delete it and fix that bundle
   before importing from it.

2. Preview, then import:

   ```bash
   uv run crucible publish --import-from "$USB" --to "$BUNDLE" --dry-run
   uv run crucible publish --import-from "$USB" --to "$BUNDLE"
   ```

   The output is the report:

   - `Imported N runs, N scores, …` — what was added.
   - `… X already there, Y conflicting (kept the published copy)` — **conflict counts are expected
     and need no action.** A record already in the dashboard is never replaced, even when the other
     machine's copy has different bytes (a rescore, or a metric added when it was published).
   - `Skipped … already published under another month folder` — should be empty; say so if not.
   - `Not imported (invalid)` — a real error: stop and show it.

   Corrections are **not** imported and not edited in place. A bad `model.base` is fixed by uploading
   one timestamped fragment with `crucible corrections add --to "$BUNDLE" --base ... --to-base ...
   --maker ... --reason ...`; uploads never touch each other, and `corrections.json` is generated from
   them at build time, newest fragment winning per `model.base`. Validate with
   `crucible corrections check --bundle "$BUNDLE"`. Never guess a maker: if the answer isn't in the
   run's own `artifact` or `publisher`, ask.

3. Confirm, without diffing thousands of files by hand:

   ```bash
   uv run crucible publish --check "$BUNDLE"
   uv run crucible publish --import-from "$USB" --to "$BUNDLE"
   ```

   Exit 0 from `--check` (it recomputes every run's content hash) and **0 added** on the second
   import are the proof the import is complete. Re-running the import is safe and cheap.

## Machine → dashboard

`scripts/publish-results.sh` runs this whole section: the dated worktree above, the dry run, the
publish, `--check`, the site data build and its privacy guard, the dashboard's checks, then the
commit, push and PR. Prefer it; the steps here are what it does and what to do by hand when it stops.

```bash
scripts/publish-results.sh --dry-run   # report what would be added, write nothing
scripts/publish-results.sh             # publish, verify, commit, push, open the PR
```

By hand, from the Crucible checkout:

```bash
uv run crucible publish --to "$BUNDLE" --dry-run
uv run crucible publish --to "$BUNDLE"
uv run crucible publish --check "$BUNDLE"
```

**Rescore only when something changed.** Publishing reuses the score records each run already has, so
a plain publish needs no `crucible checks` at all. Run it only after a task, repo, rubric or check
changed since the runs, and only for those tasks — `uv run crucible checks --task <slug>` (roughly two
minutes per 350 runs). Never run it over all of `runs/`: it takes tens of minutes and rescoring every
run buys nothing. It is also not interrupt-safe, so run it in the background: a killed run leaves a
partial `local.checks` in `meta.json` (harmless to publish, which drops `local`, but confusing later).

**Exit 1 from `publish --to` is expected** when a local record's `meta.json` drifted from a copy
published earlier (a rescore, or a field added since): it reports `rejected, run … is already
published with hash …` and keeps the published copy, which may differ in `provenance.content_hash`
and `local`. Anything else under `Not written (invalid or rejected)` is a real error — stop and show
it. `publish --check` still exits 0 in this case; check the record count it reports instead.

`bundle/manifest.json` is regenerated by every publish and has never been committed to the dashboard
repo. Leave it untracked (`git reset bundle/manifest.json` before committing) rather than adding it
to a results PR.

For pre-3.0 runs, show `uv run crucible migrate --dry-run` before migrating local data.

## Preview and deploy

In the dashboard worktree, run `npm ci`, `npm run data:gen`, `npm run check`, `npm test`, and
`npm run build`. Confirm the imported runs reached the page's data — one file per run, so no giant
diff: `ls "static/data/runs/<run_uuid>.json"` for a run you imported — or use `npm run dev` and view
`http://localhost:5173/crucible-dashboard/`.

`npm run data:gen` also runs the site privacy guard, which `publish --check` does **not**: an output
that contains an IP address or an IP-derived host name fails the build with `PrivacyError`. Usually
that is an answer quoting a local server URL or a `find` dump of the home directory. Fix the source,
never the record: withdraw the run, republish, regenerate.

```bash
uv run crucible status <model>/<task>/<timestamp> --withdrawn "answer embeds a local address; withheld from the public bundle by the site privacy guard"
```

The republish adds the status record and skips the run; `bundle/outputs/<run_uuid>.txt` from the
first publish is not needed, so drop it from the worktree if it was already written.

When asked to publish, commit the bundle changes on the feature branch and open a dashboard PR
against `main`. The Deploy workflow starts after merge. Verify the results at
`https://www.schaferandrew.com/crucible-dashboard/` once it succeeds.

## If `gh` can't authenticate

`gh pr create` failing with `HTTP 401: Bad credentials` usually means a stale legacy PAT is exported
as `GITHUB_TOKEN` (or `GH_TOKEN`), which overrides the keyring. Don't add it to a `.env`: unset it and
use the device flow, which stores the token in the keyring.

```bash
env -u GITHUB_TOKEN -u GH_TOKEN gh auth login --hostname github.com --git-protocol ssh --web
env -u GITHUB_TOKEN -u GH_TOKEN gh auth setup-git --hostname github.com   # HTTPS remotes too, not just SSH
```

Prefix later `gh` and `git` calls with `env -u GITHUB_TOKEN -u GH_TOKEN` for the rest of that shell's
life, or start a fresh one: a login shell sets neither variable.

If a shell config needs to provide the variable for tools that read it, derive it from the
keyring rather than storing a PAT (`GITHUB_TOKEN="$(env -u GITHUB_TOKEN -u GH_TOKEN gh auth token)"`).
A stale `GITHUB_TOKEN` in a secrets file sourced by `.zshrc`/`.bashrc` is the usual culprit.
