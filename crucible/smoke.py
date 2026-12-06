"""Check that a provider can complete a short request."""
from __future__ import annotations

import argparse
from urllib.error import HTTPError

from crucible import providers


def main() -> None:
    parser = argparse.ArgumentParser(prog="crucible smoke", description=__doc__)
    parser.add_argument("--model", required=True, help="Exact provider/model ID")
    parser.add_argument("--timeout", type=int, default=30, help="Request timeout in seconds (default: 30)")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    try:
        result = providers.complete(args.model, "Reply with OK.", timeout=args.timeout, max_tokens=512)
    except HTTPError as exc:
        parser.exit(1, f"{args.model}: completion failed with HTTP {exc.code}\n")
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{args.model}: completion failed: {exc}\n")

    if not (result.get("text") or "").strip():
        parser.exit(1, f"{args.model}: completion returned no answer text\n")
    print(f"{args.model}: completion succeeded ({result['duration_s']:.2f}s)")
