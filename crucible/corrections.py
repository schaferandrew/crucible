#!/usr/bin/env python3
"""`crucible corrections`: add, check and aggregate correction fragments.

A correction is one small timestamped file under ``<bundle>/corrections/``, never an edit to a shared
list. That is what makes it uploadable: two machines (or two people) add files and never touch the
same bytes, and ``corrections.json`` is derived at build time instead of being rewritten.

  <bundle>/corrections/<yyyy-mm-ddThhmmssZ>-<slug>.json
  {"record": "correction", "format_version": 1, "at": "2026-12-01T06:10:00Z",
   "by": "duskfall", "note": "why this upload exists",
   "models": [{"base": "lfm3-omni-2b@q8_0", "to_base": "liquid/lfm3-omni-2b", "maker": "liquid",
               "reason": "LM Studio key with the quant tag; Liquid AI's LFM3 Omni (artifact ...)"}],
   "publishers": [{"from": "LiquidAI", "to": "liquid"}]}

Aggregating folds them oldest-first, so for the same ``base`` (or the same recorded publisher
spelling) the most recent fragment wins and everything else accumulates. Nothing is deleted: an
older fragment still explains how a value was recorded.

    crucible corrections add --to <bundle> --base ... --to-base ... --maker ... --reason ...
    crucible corrections check --bundle <bundle>
    crucible corrections aggregate --bundle <bundle> [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FRAGMENT_DIR = "corrections"
FRAGMENT = "correction"
FORMAT_VERSION = 1
MODELS = "models"
PUBLISHERS = "publishers"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", str(text).lower()).strip("-") or "correction"


def stamp(when: datetime | None = None) -> str:
    """`2026-12-01T06:10:00Z`: sortable, in the file name and in the record, so they can never disagree."""
    when = when or datetime.now(timezone.utc)
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fragment_path(folder: Path, at: str, base: str, taken: set[str] | None = None) -> Path:
    """A file name nothing else uses: the timestamp, the base, and -2, -3 for a repeated second."""
    name = f"{at.replace(':', '').replace('-', '')}-{slug(base)}"
    path, n = folder / f"{name}.json", 1
    while path.exists() or (taken and path.name in taken):
        n += 1
        path = folder / f"{name}-{n}.json"
    return path


def problems(data, name: str = "fragment") -> list[str]:
    """What's wrong with one fragment, checked the same way for every upload."""
    found = []
    if not isinstance(data, dict):
        return [f"{name}: not an object"]
    if data.get("record") != FRAGMENT:
        found.append(f'{name}: record must be "{FRAGMENT}"')
    if data.get("format_version") != FORMAT_VERSION:
        found.append(f"{name}: format_version must be {FORMAT_VERSION}")
    if not data.get("at"):
        found.append(f'{name}: missing "at" (the timestamp that decides which fragment wins)')
    else:
        try:
            datetime.strptime(str(data["at"]), "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            found.append(f'{name}: "at" must look like 2026-12-01T06:10:00Z, got {data["at"]!r}')
    if not data.get(MODELS) and not data.get(PUBLISHERS):
        found.append(f'{name}: nothing to apply (needs "{MODELS}" or "{PUBLISHERS}")')
    for m in data.get(MODELS) or []:
        for key in ("base", "to_base", "maker", "reason"):
            if not m.get(key):
                found.append(f'{name}: model {m.get("base") or "?"}: missing "{key}"')
        if m.get("to_base") and m.get("maker") and not str(m["to_base"]).startswith(str(m["maker"]) + "/"):
            found.append(f'{name}: model {m.get("base")}: maker {m["maker"]!r} is not the start of {m["to_base"]!r}')
    for p in data.get(PUBLISHERS) or []:
        for key in ("from", "to"):
            if not p.get(key):
                found.append(f'{name}: publisher entry: missing "{key}"')
    return found


def load_fragments(folder: Path) -> tuple[list[dict], list[str]]:
    """The fragments oldest first, and every problem found while reading them."""
    found: list[str] = []
    fragments = []
    if not folder.is_dir():
        return fragments, found
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            found.append(f"{path.name}: not valid JSON ({e.msg})")
            continue
        found += problems(data, path.name)
        if isinstance(data, dict):
            fragments.append({**data, "_name": path.name})
    fragments.sort(key=lambda f: (str(f.get("at") or ""), [
        int(part) if index % 2 else part
        for index, part in enumerate(re.split(r"(\d+)", Path(f["_name"]).stem))
    ]))
    return fragments, found


def aggregate(fragments: list[dict]) -> dict:
    """Latest fragment wins per `base` / recorded spelling; everything else accumulates."""
    models: dict[str, dict] = {}
    publishers: dict[str, dict] = {}
    for f in fragments:
        for m in f.get(MODELS) or []:
            models[m["base"]] = {**m, "from": f["_name"]}
        for p in f.get(PUBLISHERS) or []:
            publishers[p["from"]] = {**p, "from_fragment": f["_name"]}
    return {"record": "corrections", "format_version": 3,
            "models": [{k: v for k, v in m.items() if k != "from"} for _, m in sorted(models.items())],
            "publishers": [{k: v for k, v in p.items() if k != "from_fragment"} for _, p in sorted(publishers.items())]}


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def add(args) -> int:
    folder = Path(args.to) / FRAGMENT_DIR
    at = stamp()
    record = {"record": FRAGMENT, "format_version": FORMAT_VERSION, "at": at, "models": [], "publishers": []}
    if args.by:
        record["by"] = args.by
    if args.note:
        record["note"] = args.note
    if args.base:
        entry = {"base": args.base, "to_base": args.to_base, "maker": args.maker, "reason": args.reason}
        if args.publisher:
            entry["publisher"] = args.publisher
        record[MODELS] = [entry]
    if args.from_spelling:
        record[PUBLISHERS] = [{"from": args.from_spelling, "to": args.publisher_to}]
    found = problems(record, "the correction")
    if found:
        print("Not written:\n  " + "\n  ".join(found))
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        path = fragment_path(folder, at, args.base or args.from_spelling)
        try:
            with path.open("x", encoding="utf-8") as target:
                target.write(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
            break
        except FileExistsError:
            continue
    print(f"Added {path}")
    return 0


def check(args) -> int:
    bundle = Path(args.bundle)
    fragments, found = load_fragments(bundle / FRAGMENT_DIR)
    if not fragments and not found:
        print(f"{bundle / FRAGMENT_DIR}: no fragments yet (a correction is one file here)")
        return 0
    if found:
        print(f"{len(found)} problem(s) in {bundle / FRAGMENT_DIR}:\n  " + "\n  ".join(found[:50]))
        return 1
    latest = aggregate(fragments)
    print(f"{bundle / FRAGMENT_DIR}: {len(fragments)} fragments, {len(latest['models'])} models and "
          f"{len(latest['publishers'])} publisher spellings after aggregation — all valid")
    return 0


def aggregate_cmd(args) -> int:
    bundle = Path(args.bundle)
    fragments, found = load_fragments(bundle / FRAGMENT_DIR)
    if found:
        print(f"{len(found)} problem(s); nothing written:\n  " + "\n  ".join(found[:50]))
        return 1
    data = aggregate(fragments)
    path = bundle / "corrections.json"
    before = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    changed = before != data
    if changed and not args.dry_run:
        write_json(path, data)
    verb = "would update" if args.dry_run and changed else ("updated" if changed else "unchanged")
    print(f"{path}: {verb} — {len(fragments)} fragments -> {len(data['models'])} models, "
          f"{len(data['publishers'])} publisher spellings")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="crucible corrections", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="Write one timestamped correction fragment into a bundle")
    p.add_argument("--to", required=True, help="The bundle folder (its corrections/ gets the file)")
    p.add_argument("--base", help="The model.base exactly as the runs recorded it")
    p.add_argument("--to-base", dest="to_base", help="<maker>/<model> it should be read as")
    p.add_argument("--maker", help="Who trained the weights")
    p.add_argument("--reason", help="Why the alias is right — a reader has to be able to check it")
    p.add_argument("--publisher", help="Packager, only when the runs recorded none")
    p.add_argument("--from-spelling", dest="from_spelling", help="Instead of a model: a recorded publisher spelling to map")
    p.add_argument("--to-spelling", dest="publisher_to", help="The spelling it should be read as")
    p.add_argument("--by", help="Who is uploading (machine or person), for the record")
    p.add_argument("--note", help="Optional note about this upload")
    p.set_defaults(func=add)

    p = sub.add_parser("check", help="Validate every fragment in a bundle")
    p.add_argument("--bundle", required=True)
    p.set_defaults(func=check)

    p = sub.add_parser("aggregate", help="Fold the fragments into corrections.json (newest wins)")
    p.add_argument("--bundle", required=True)
    p.add_argument("--dry-run", action="store_true", help="Say what would change; write nothing")
    p.set_defaults(func=aggregate_cmd)

    args = parser.parse_args()
    if args.command == "add" and args.base and not (args.to_base and args.maker and args.reason):
        parser.error("--base needs --to-base, --maker and --reason (never guess a maker)")
    if args.command == "add" and args.from_spelling and not args.publisher_to:
        parser.error("--from-spelling needs --to-spelling")
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
