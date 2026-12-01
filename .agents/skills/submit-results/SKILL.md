---
name: submit-results
description: Package a Crucible batch or selected local runs into a ZIP for the public dashboard submission form.
---

# Package Crucible results

Use the batch ID printed by `crucible run` to package one invocation's task runs together.
Run the installed CLI or use this command from the Crucible checkout.

```sh
uv run crucible submit --batch BATCH_ID --output crucible-results.zip
```

If the contributor used a custom `crucible run --output DIR`, add `--runs DIR`. The command
reports how many of the scheduled tasks produced run records. A run interrupted or resumed in
another invocation may span batches. If all the desired runs are under one dedicated output
directory, package it with `crucible submit --from-directory DIR`. Use repeated `--run PATH` to
choose individual run directories from mixed results.

If validation fails, report the error. On success, give the contributor the ZIP path and the
[GitHub submission form](https://github.com/schaferandrew/crucible-dashboard/issues/new?template=submit-results.yml).
Ask them to review the included records and model outputs before attaching the ZIP to the public issue.
GitHub posts the review pull request link on the issue when validation succeeds.
