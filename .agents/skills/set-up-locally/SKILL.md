---
name: set-up-locally
description: Set up Crucible on a local machine and configure provider endpoints and credentials. Use when asked to install Crucible locally, prepare its environment, or connect an existing local provider.
---

Use `uv run crucible` from the checkout. It syncs the project environment as needed, including after updates. If the user wants bare `crucible` on PATH, install it with `uv tool install --editable .`. Refresh that separate install after updates with `uv tool install --editable --force .`. Crucible needs the editable install to find the checkout’s task files.

If `.env` is absent, copy `.env.sample` to `.env`. Preserve existing settings and add only the providers the user needs. Use `.env.sample` to find the supported URL overrides and key names.

Crucible reads provider settings from `.env` in the directory where it is invoked. Exported variables take precedence. Keep credentials out of the sample, Git, and tool output.

For Unsloth, use the Studio API key and the Studio URL if it differs from the loopback default. The wizard lists loaded models and available source copies. Exit the picker after verifying discovery unless the user asked to load or benchmark a model. When loading from disk, verify that Unsloth reports at least 32,768 context tokens.
