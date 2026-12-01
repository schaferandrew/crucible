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
PREVIEW=/absolute/path/to/crucible-dashboard-publish
git -C "$DASHBOARD" fetch origin main
git -C "$DASHBOARD" worktree add -b publish-results "$PREVIEW" origin/main
BUNDLE="$PREVIEW/bundle"
```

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

From the Crucible checkout, verify versions and suites and refresh scores with
`uv run crucible versions`, `uv run crucible suite verify`, and `uv run crucible checks`.

```bash
uv run crucible publish --to "$BUNDLE" --dry-run
uv run crucible publish --to "$BUNDLE"
uv run crucible publish --check "$BUNDLE"
```

For pre-3.0 runs, show `uv run crucible migrate --dry-run` before migrating local data.

## Preview and deploy

In the dashboard worktree, run `npm ci`, `npm run data:gen`, `npm run check`, `npm test`, and
`npm run build`. Confirm the imported runs reached the page's data — one file per run, so no giant
diff: `ls "static/data/runs/<run_uuid>.json"` for a run you imported — or use `npm run dev` and view
`http://localhost:5173/crucible-dashboard/`.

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
