---
name: set-up-locally
description: Set up Crucible on a local machine and configure provider endpoints and credentials. Use when asked to install Crucible locally, prepare its environment, or connect an existing local provider.
---

Run `uv sync` from the checkout. If `.env` is absent, copy `.env.sample` to `.env`. Preserve existing settings and add only the providers the user needs. Use `.env.sample` to find the supported URL overrides and key names.

Crucible reads provider settings from `.env` in the directory where it is invoked. Exported variables take precedence. Keep credentials out of the sample, Git, and tool output.

For Unsloth, use the Studio API key and the Studio URL if it differs from the loopback default. Use the model already loaded by the user. Verify discovery in `uv run crucible run` and exit the picker before starting inference unless the user asked to run a benchmark.
