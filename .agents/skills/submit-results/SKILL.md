---
name: submit-results
description: Package selected local Crucible runs into a ZIP for the public dashboard submission form.
---

# Package Crucible results

Identify the run directories the contributor wants to share. Each directory contains `meta.json`.
Use the installed CLI or run it from the Crucible checkout. Repeat `--run` for each selected directory.

```sh
uv run crucible submit --run 'runs/<model>/<task>/<timestamp>' --output crucible-results.zip
```

If validation fails, report the error and leave the source run files intact. On success, give the
contributor the ZIP path and the [GitHub submission form](https://github.com/schaferandrew/crucible-dashboard/issues/new?template=submit-results.yml).
Ask them to review the included records and model outputs before attaching the ZIP to the public issue.
GitHub posts the review pull request link on the issue when validation succeeds.
