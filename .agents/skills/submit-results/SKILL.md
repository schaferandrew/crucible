---
name: submit-results
description: Find the right local Crucible batch, package its ZIP, and follow the dashboard submission until the bot opens a review PR or reports a problem.
---

# Submit Crucible results

Use this for requests such as “submit the suite I just ran” or “check my results submission.”
From the Crucible checkout, use `uv run crucible`. Use the installed `crucible` command when working
outside the checkout.

## Find the batch

1. Use a batch ID from the user's run or terminal output when available. Otherwise run
   `crucible submit --list-batches --json`. For a run started with `crucible run --output DIR`,
   add `--runs DIR` to the listing and packaging commands.
2. Match the request against the batch's model, start time, task IDs, harnesses, and recorded versus
   planned counts. If there is one clear match, use it and tell the user which batch you found.
   If several fit, give the user the few relevant options with model, time, and task coverage.
   “Latest” means the most recent matching batch, ordered by its last recorded task.
3. If the relevant invocation is still running, follow its existing job through completion before
   packaging. A partial count shows the records currently available. Use the job state to distinguish
   an active run from a stopped one. For a stopped batch, report the count and confirm whether its
   partial results are what the user wants, unless they already asked to submit them.
4. For runs created before batch IDs, use `crucible submit --from-directory DIR` when the known
   dedicated output directory contains exactly the intended results. Use repeated `--run PATH`
   for an explicit selection from mixed results. Each resumed invocation has a separate batch.
5. Check eligibility before packaging a mixed batch. The dashboard reproduces scores from the
   final answer using its pinned Crucible release. Runs that require workspace files, hidden tests,
   or session evidence cannot be verified from the current ZIP. Use repeated `--run PATH` to keep
   those runs out of the upload. The bot opens a PR only if every included run verifies.

## Package and hand off

Run `crucible submit --batch BATCH_ID --output crucible-results-BATCH_ID.zip` with the selected ID.
Choose a fresh output path if that file already exists. Report the actual archived run count and ZIP
path. Give the contributor the [GitHub submission form](https://github.com/schaferandrew/crucible-dashboard/issues/new?template=submit-results.yml).
The issue and attachment are public. Have the contributor review the records and outputs, attach the
ZIP in the **Results ZIP** field, and share the issue link. Ask for explicit authorization before publishing anything on their behalf.

## Follow the issue

When the user asks to track a submission, use its exact issue URL in
`schaferandrew/crucible-dashboard`. If the URL is missing, look for a matching issue by author,
ZIP filename and submission time, then ask for the link if the match is ambiguous or absent.

Read the issue's `community-results` label and the results bot's comments. The corresponding
Actions run is named `Results submission #ISSUE_NUMBER`. Use the GitHub connector or `gh` to check
the issue, that run, and the linked PR. Follow a queued or running job through its outcome, sharing
concise progress if it takes time.

Stop when the bot links a PR, reports that the batch was already submitted, or rejects the ZIP.
Return the PR link and review status, or the exact rejection and the next actionable step.
On `verification-failed`, explain the listed failures. The uploader can edit the issue with a
corrected ZIP. On `verification-retryable`, report the workflow error and retry status. If the
Action fails without a bot reply, inspect the failed step and give the user its run link and the
specific blocker. The maintained review PR is the end of the submission flow.
