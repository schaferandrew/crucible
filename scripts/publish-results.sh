#!/usr/bin/env bash
# Publish this machine's Crucible runs into the crucible-dashboard bundle and open a PR.
#
# Runs, by hand, the whole "Machine -> dashboard" flow from the publish-results skill:
# a dated results worktree, `crucible publish`, `publish --check`, the site data build and its
# privacy guard, the dashboard's checks, and the commit/push/PR.
#
#   scripts/publish-results.sh --dry-run      # report what would be added, write nothing
#   scripts/publish-results.sh                # publish, verify, commit, push, open a PR
#   scripts/publish-results.sh --no-pr        # as above, but stop after the push
#
# It never edits a published record and never runs `crucible checks`: publishing reuses the score
# records each run already has. See the skill for when rescoring is actually needed.
set -euo pipefail

# A stale PAT exported by a shell config overrides the keyring and makes `gh` fail with 401.
unset GITHUB_TOKEN GH_TOKEN

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DASHBOARD=${CRUCIBLE_DASHBOARD:-"$ROOT/../crucible-dashboard"}
TAG=$(date +%Y%m%d)
RUNS="$ROOT/runs"
DRY_RUN=0
SKIP_VERIFY=0
OPEN_PR=1
WORKTREE=""

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
step() { printf '\n== %s\n' "$*"; }

usage() {
    cat <<'USAGE'
usage: scripts/publish-results.sh [options]

  --dashboard DIR   crucible-dashboard checkout (default: $CRUCIBLE_DASHBOARD or ../crucible-dashboard)
  --worktree DIR    where to create the results worktree (default: <dashboard>-publish-<date>)
  --runs DIR        local runs folder (default: <crucible>/runs, or the main worktree's runs/)
  --date TAG        date suffix for the branch and worktree (default: today, YYYYMMDD)
  --dry-run         stop after `crucible publish --dry-run` reports what would be added
  --skip-verify     commit without running npm ci/data:gen/check/test/build
  --no-pr           commit and push, but do not open the pull request
  -h, --help        this text
USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dashboard) DASHBOARD=${2:?--dashboard needs a path}; shift 2 ;;
        --worktree) WORKTREE=${2:?--worktree needs a path}; shift 2 ;;
        --runs) RUNS=${2:?--runs needs a path}; shift 2 ;;
        --date) TAG=${2:?--date needs a value}; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        --skip-verify) SKIP_VERIFY=1; shift ;;
        --no-pr) OPEN_PR=0; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
done

[ -f "$ROOT/pyproject.toml" ] && [ -d "$ROOT/crucible" ] || die "$ROOT is not a Crucible checkout"
# `runs/` is gitignored, so a worktree has none: fall back to the main checkout's.
if [ ! -d "$RUNS" ] && [ "$RUNS" = "$ROOT/runs" ]; then
    MAIN=$(git -C "$ROOT" worktree list --porcelain | sed -n 's/^worktree //p' | head -1)
    [ -n "$MAIN" ] && [ -d "$MAIN/runs" ] && RUNS="$MAIN/runs"
fi
[ -d "$RUNS" ] || die "no runs folder at $RUNS (pass --runs)"
[ -d "$DASHBOARD/.git" ] || [ -f "$DASHBOARD/.git" ] || die "no dashboard checkout at $DASHBOARD (use --dashboard)"
DASHBOARD=$(cd "$DASHBOARD" && pwd)

# A dated branch: plain `publish-results` almost always exists from an earlier publish.
BRANCH="publish-results-$TAG"
if git -C "$DASHBOARD" show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
    BRANCH="$BRANCH-$(date +%H%M)"
fi
[ -n "$WORKTREE" ] || WORKTREE="$DASHBOARD-publish-$TAG"
if [ -e "$WORKTREE" ]; then
    die "$WORKTREE already exists. Reuse it by removing it first (git -C \"$DASHBOARD\" worktree remove \"$WORKTREE\") or pass --worktree."
fi
BUNDLE="$WORKTREE/bundle"

LOG_DIR=$(mktemp -d "${TMPDIR:-/tmp}/crucible-publish.XXXXXX" 2>/dev/null || mktemp -d /tmp/crucible-publish.XXXXXX)
LOG_DIR=${LOG_DIR%/}

step "Results worktree: $BRANCH -> $WORKTREE"
git -C "$DASHBOARD" fetch origin main --quiet
git -C "$DASHBOARD" worktree add -b "$BRANCH" "$WORKTREE" origin/main

cleanup_note() {
    printf '\nWorktree left in place for inspection:\n  %s\nRemove it with:\n  git -C "%s" worktree remove "%s"\n' \
        "$WORKTREE" "$DASHBOARD" "$WORKTREE"
}

# Publish exits 1 when a local record's meta.json drifted from a copy published earlier: expected,
# and the published copy is kept. Anything else under "Not written" is a real error.
publish_report() {
    local log=$1 rejected settled
    head -1 "$log"
    grep -qE '^(Would add|Added) [0-9]+ runs' "$log" || { cat "$log" >&2; die "publish produced no report (see above)"; }
    rejected=$(grep -cE '^[[:space:]]+runs/.*: (rejected|invalid)' "$log" || true)
    settled=$(grep -cE '^[[:space:]]+runs/.*: rejected, run .* is already published with hash' "$log" || true)
    if [ "${rejected:-0}" != "${settled:-0}" ]; then
        grep -E '^[[:space:]]+runs/' "$log" | grep -v 'already published with hash' >&2
        die "publish rejected records for a reason other than earlier publication (see above)"
    fi
    if [ "${settled:-0}" != 0 ]; then
        printf 'note: %s record(s) already published with different bytes; the published copy was kept.\n' "$settled"
    fi
}

step "What would be added"
_STATUS=0
(cd "$ROOT" && uv run crucible publish --runs "$RUNS" --to "$BUNDLE" --dry-run) > "$LOG_DIR/dry.log" 2>&1 || _STATUS=$?
publish_report "$LOG_DIR/dry.log"
ADDED=$(sed -nE 's/^(Would add|Added) ([0-9]+) runs.*/\2/p' "$LOG_DIR/dry.log" | head -1)
if [ "$DRY_RUN" = 1 ]; then
    printf '\nDry run only; nothing was written. Full log: %s/dry.log\n' "$LOG_DIR"
    cleanup_note
    exit 0
fi
if [ "${ADDED:-0}" = 0 ]; then
    printf '\nNothing new to publish; exiting.\n'
    cleanup_note
    exit 0
fi

step "Publishing"
_STATUS=0
(cd "$ROOT" && uv run crucible publish --runs "$RUNS" --to "$BUNDLE") > "$LOG_DIR/publish.log" 2>&1 || _STATUS=$?
publish_report "$LOG_DIR/publish.log"

step "Validating the bundle"
if ! (cd "$ROOT" && uv run crucible publish --check "$BUNDLE") > "$LOG_DIR/check.log" 2>&1; then
    cat "$LOG_DIR/check.log" >&2
    die "the bundle failed --check"
fi
printf 'valid (warnings are pre-existing runs; see %s/check.log)\n' "$LOG_DIR"

if [ "$SKIP_VERIFY" = 1 ]; then
    printf 'note: --skip-verify, so the site data, checks, tests and build were not run.\n'
else
    step "Site data (this also runs the privacy guard)"
    [ -d "$WORKTREE/node_modules" ] && HAVE_MODULES=1 || HAVE_MODULES=0
    if [ "$HAVE_MODULES" = 0 ]; then
        (cd "$WORKTREE" && npm ci) > "$LOG_DIR/npm-ci.log" 2>&1 || { tail -20 "$LOG_DIR/npm-ci.log" >&2; die "npm ci failed"; }
    fi
    if ! (cd "$WORKTREE" && npm run data:gen) > "$LOG_DIR/data-gen.log" 2>&1; then
        if grep -q "PrivacyError" "$LOG_DIR/data-gen.log"; then
            HIT=$(grep -oE 'outputs/[0-9a-f-]+\.txt: IP address' "$LOG_DIR/data-gen.log" | head -1 | sed 's|outputs/||; s|\.txt.*||')
            printf '\nThe site privacy guard refused an output that carries an IP address or IP-derived host:\n\n' >&2
            grep -A2 "PrivacyError" "$LOG_DIR/data-gen.log" | sed 's/^/  /' >&2
            if [ -n "$HIT" ]; then
                RUN=$(python3 - "$BUNDLE" "$HIT" <<'PY'
import json, pathlib, sys
bundle, uuid = pathlib.Path(sys.argv[1]), sys.argv[2]
for f in (bundle / "runs").rglob(f"{uuid}.json"):
    print(json.loads(f.read_text(encoding="utf-8")).get("run_path", ""))
    break
PY
)
                printf '\nWithdraw that run so the publish skips it, then re-run this script:\n\n' >&2
                printf '  cd %s && uv run crucible status %s --withdrawn "answer embeds a local address; withheld from the public bundle by the site privacy guard"\n\n' \
                    "$ROOT" "${RUN:-<run path>}" >&2
                printf 'Never hand-edit a published record; `--check` does not catch this, only the build does.\n' >&2
            fi
        else
            tail -20 "$LOG_DIR/data-gen.log" >&2
        fi
        cleanup_note
        exit 1
    fi
    tail -3 "$LOG_DIR/data-gen.log"

    step "Dashboard checks"
    (cd "$WORKTREE" && npm run check) > "$LOG_DIR/check-svelte.log" 2>&1 || { tail -20 "$LOG_DIR/check-svelte.log" >&2; die "npm run check failed"; }
    (cd "$WORKTREE" && npm test) > "$LOG_DIR/test.log" 2>&1 || { tail -20 "$LOG_DIR/test.log" >&2; die "npm test failed"; }
    (cd "$WORKTREE" && npm run build) > "$LOG_DIR/build.log" 2>&1 || { tail -20 "$LOG_DIR/build.log" >&2; die "npm run build failed"; }
    grep -hE "svelte-check found|Tests +[0-9]+ passed" "$LOG_DIR/check-svelte.log" "$LOG_DIR/test.log" || true
fi

step "Committing"
git -C "$WORKTREE" add bundle
# Generated by publish on every run and never committed.
git -C "$WORKTREE" reset --quiet bundle/manifest.json 2>/dev/null || true
if git -C "$WORKTREE" diff --cached --quiet; then
    printf 'Nothing staged; exiting.\n'
    cleanup_note
    exit 0
fi
FILES=$(git -C "$WORKTREE" diff --cached --name-only | wc -l | tr -d ' ')
git -C "$WORKTREE" commit --quiet -F - <<MSG
Publish ${ADDED} runs from local Crucible

Published with \`crucible publish --to\`: ${ADDED} run records with their score, output and
status records (${FILES} bundle files).

\`crucible publish --check\` passes; site data, svelte-check, tests and build pass locally.
MSG
git -C "$WORKTREE" log --oneline -1

step "Pushing"
git -C "$WORKTREE" push --quiet -u origin "$BRANCH"
printf 'pushed %s\n' "$BRANCH"

if [ "$OPEN_PR" = 0 ]; then
    printf '\nSkipped the PR (--no-pr). Open it with:\n  gh pr create --base main --head %s\n' "$BRANCH"
    cleanup_note
    exit 0
fi

step "Opening the pull request"
SLUG=$(cd "$DASHBOARD" && gh repo view --json nameWithOwner -q .nameWithOwner)
gh pr create --repo "$SLUG" --base main --head "$BRANCH" \
    --title "Publish ${ADDED} runs from local Crucible" \
    --body "$(cat <<BODY
Publishes local Crucible runs to the results bundle with \`crucible publish --to\`.

- ${ADDED} runs, published from \`$(basename "$ROOT")\`
- \`crucible publish --check\` passes
- Site data (privacy guard), svelte-check, tests and build pass locally

The new runs are present in the generated data under \`static/data/runs/\`.
BODY
)"

printf '\nDone. The Deploy workflow runs after merge.\n'
cleanup_note
