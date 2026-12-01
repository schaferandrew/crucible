#!/usr/bin/env python3
"""`crucible publish`: write results into the dashboard's data folder as bundle format 3.

Format 3 (docs/bundle-format.md) is one file per thing, so publishing only ever adds files:

  <to>/catalog/<suite>.json                          what each suite is: tasks, tiers, weights
  <to>/runs/<yyyy-mm>/<run_uuid>.json                one run record, never edited
  <to>/scores/<yyyy-mm>/<run_uuid>.r<n>.<method>.json one score record per rubric version and method
  <to>/status/<run_uuid>.json                        status records (invalidations), append-only
  <to>/corrections.json                              model fields the page reads differently, owned by the
                                                     published bundle: entries are only ever appended
  <outputs>/<run_uuid>.txt                           the model's full output, outside _data

Publishing twice writes nothing; nothing published is deleted or rewritten, except the latest
suite's catalog (task names and summaries may change) and status/corrections files, which are only
appended to. corrections.json belongs to the bundle (the dashboard adds entries there), so a publish
merges in the entries this checkout's corrections.yaml has and the bundle lacks, never rewriting what
is already published. Every file is validated before it's written, and `crucible publish --check <to>`
validates a folder and recomputes every run's content hash.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import sys
from pathlib import Path

from crucible import checks, exporter, provenance, runrecord, suites, workspace

SCHEMAS = Path(__file__).parent / "schemas"
SCHEMA_PATH = SCHEMAS / "results.schema.json"   # format 2 (`crucible export --format 2`)
RECORD_SCHEMAS = {kind: SCHEMAS / f"{kind}.schema.json" for kind in ("catalog", "run", "score", "status", "corrections")}
# Reviewed fixes for badly recorded model fields (corrections.yaml), published whole on every publish
CORRECTIONS_SOURCE = Path(__file__).resolve().parents[1] / "corrections.yaml"
CORRECTIONS_FILE = "corrections.json"
# Counts additive, optional fields across the bundle (docs/versioning.md#bundle-format). 1: model.origin on runs;
# 2: corrections.json and model.reasoning.resolved_source
FORMAT_REVISION = 2
# Where publish writes when --to isn't given: the portfolio checkout next to this one
DEFAULT_DIRS = [Path(os.environ["CRUCIBLE_PUBLISH_DIR"])] if os.environ.get("CRUCIBLE_PUBLISH_DIR") else []
DEFAULT_DIRS.append(Path(__file__).resolve().parents[2] / "crucible-dashboard" / "bundle")
CHANGELOG_URL = "https://github.com/schaferandrew/crucible/blob/main/SUITE_CHANGELOG.md"

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
         "boolean": bool, "null": type(None)}


def problems(data, schema: dict | None = None, path: str = "$") -> list[str]:
    """Where data breaks the schema (the subset it uses: type, enum, required, properties, items)."""
    schema = schema if schema is not None else json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    found = []
    types = schema.get("type")
    if types:
        allowed = tuple(t for name in ([types] if isinstance(types, str) else types) for t in
                        (TYPES[name] if isinstance(TYPES[name], tuple) else (TYPES[name],)))
        # bool is an int in Python; don't let True pass as a number
        if not isinstance(data, allowed) or (isinstance(data, bool) and bool not in allowed):
            return [f"{path}: expected {types}, got {type(data).__name__}"]
    if "enum" in schema and data not in schema["enum"]:
        found.append(f"{path}: {data!r} isn't one of {schema['enum']}")
    if isinstance(data, dict):
        found += [f"{path}: missing '{key}'" for key in schema.get("required", []) if key not in data]
        for key, sub in schema.get("properties", {}).items():
            if key in data:
                found += problems(data[key], sub, f"{path}.{key}")
    if isinstance(data, list) and "items" in schema:
        for i, item in enumerate(data):
            found += problems(item, schema["items"], f"{path}[{i}]")
    return found


def record_problems(kind: str, data) -> list[str]:
    return problems(data, json.loads(RECORD_SCHEMAS[kind].read_text(encoding="utf-8")))


def machine_name() -> str:
    return re.sub(r"[^a-z0-9-]+", "-", platform.node().split(".")[0].lower()).strip("-") or "machine"


# --------------------------------------------------------------------------
# Records as published
# --------------------------------------------------------------------------

def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def content_hash(record: dict, output: str | None) -> str:
    """SHA-256 over the run record without its provenance, plus the output text: an edited copy shows."""
    digest = hashlib.sha256(canonical({k: v for k, v in record.items() if k != "provenance"}))
    digest.update(b"\0" + (output or "").encode("utf-8"))
    return "sha256:" + digest.hexdigest()


def month(record: dict) -> str:
    return (record.get("started_at") or "unknown")[:7] or "unknown"


def derived_metrics(run_dir: Path, meta: dict) -> dict:
    """Metrics 3.5.0 records at run time, worked out from a run's stored artifacts for an older run.

    meta.json is never edited, so a run made before the metric existed gets it here, in the record being
    published. Nothing is added when the harness's timing files are gone or report no token counts.
    """
    from crucible.agents import AGENTS
    from crucible.metrics import timing_summary
    metrics = meta.get("metrics") or {}
    agent = AGENTS.get((meta.get("harness") or {}).get("id"))
    if agent is None or "output_tokens_per_s" in metrics:
        return {}
    speed = timing_summary(agent.response_timings(run_dir))["output_tokens_per_s"]
    return {"output_tokens_per_s": speed} if speed is not None else {}


def published_run(meta: dict, output: str | None) -> dict:
    """The run record as it's published: no local fields, an output reference and its content hash."""
    record = runrecord.published(meta)
    record["output_ref"] = f"outputs/{record['run_uuid']}.txt" if output else None
    record["provenance"] = {**runrecord.null_provenance(), **(record.get("provenance") or {})}
    record["provenance"]["content_hash"] = content_hash(record, output)
    return record


def published_score(score: dict) -> dict:
    # The scored text is the published output; it isn't repeated in every score record
    return {k: v for k, v in score.items() if k != "checked_text"}


def score_name(score: dict) -> str:
    return f"{score['run_uuid']}.r{score['rubric_version']}.{score['method']}.json"


# --------------------------------------------------------------------------
# Catalog
# --------------------------------------------------------------------------

def _scoring(p: dict) -> dict:
    from crucible import graders
    rubric = p.get("rubric") or []
    if p.get("grader"):
        expected = graders.expected_tests(p["grader"]) if checks.per_test(p) else None
        if checks.per_test(p):
            return {"method": "hidden_tests", "unit": "tests", "total": len(expected) if expected else None,
                    "scale": runrecord.SCALE}
        return {"method": "hidden_tests", "unit": "points", "total": sum(i["max_score"] for i in rubric),
                "scale": runrecord.SCALE}
    if checks.fully_checked(p):
        return {"method": "checks", "unit": "points", "total": sum(i["max_score"] for i in rubric), "scale": runrecord.SCALE}
    return {"method": "judge", "unit": "points", "total": sum(i.get("max_score", 0) for i in rubric), "scale": runrecord.SCALE}


def catalog(suite_name: str, suites_dir: Path | None = None) -> dict:
    """What a suite is, for the dashboard: every label, threshold and weight it needs, so it hard-codes none."""
    from crucible.agents import AGENTS
    from crucible.taxonomy import (AREAS, CATEGORY_WEIGHTS, MODE_BLURBS, MODE_HARNESSES, MODE_LABELS, MODES,
                                   TIER_INFO, mode_for)
    suite = suites.load(suite_name, suites_dir)
    all_names = suites.names(suites_dir)
    pinned = suites.pins(suite)
    tie = suite.get("tiebreak") or {}
    first_pinned = {}
    for name in all_names:
        for task_id in suites.pins(suites.load(name, suites_dir)):
            first_pinned.setdefault(task_id, name)
    weights = suite.get("category_weights") or CATEGORY_WEIGHTS
    tiers = {t["id"]: t for t in suite.get("tiers") or []}
    tasks = []
    for task_id in workspace.all_task_ids():
        p = workspace.load_task(task_id)
        pin = pinned.get(task_id)
        task_version = pin or (tie if tie.get("id") == task_id else p)
        tasks.append({
            "id": task_id, "name": p.get("name"), "aliases": list(p.get("aliases") or []),
            "mode": mode_for(p), "area": p.get("area"),
            "category": (pin or p).get("category"), "tier": (pin or p).get("tier"),
            "status": "active" if pin else ("retired" if p.get("status") == "retired" else "provisional"),
            "version": task_version.get("version"), "rubric_version": task_version.get("rubric_version"),
            "weight": pin.get("weight") if pin else None,
            "scoring": _scoring(p),
            "criteria": [{"id": i["criterion"], "label": i["criterion"], "max_score": i.get("max_score")}
                         for i in p.get("rubric") or []],
            "summary": exporter._first_sentence(p.get("prompt", "")),
            "prompt": (p.get("prompt") or "").strip(),
            "rules": [c.get("rule", c["type"]) for c in p.get("checks") or []],
            "added_in": first_pinned.get(task_id),
        })
    newest = all_names[-1] == suite_name
    return {
        "format_version": runrecord.FORMAT_VERSION, "format_revision": FORMAT_REVISION,
        "suite": {"id": suite_name, "version": suite.get("version"), "cut_at": suite.get("cut_at"),
                  "status": "current" if newest else "past",
                  "changelog_url": f"{CHANGELOG_URL}#suite-{suite_name.replace('.', '')}"},
        "crucible_version": provenance.crucible_version(),
        "scoring_policy": {**(suite.get("scoring_policy") or {}),
                           **({"tiebreak_task": tie["id"]} if tie else {})},
        "modes": [{"id": m, "label": MODE_LABELS[m], "blurb": MODE_BLURBS[m], "order": i + 1} for i, m in enumerate(MODES)],
        "areas": [{"id": a, "label": label, "mode": m, "order": i + 1}
                  for m in MODES for i, (a, label) in enumerate(AREAS[m].items())],
        "categories": [{"id": c, "label": c.replace("_", " ").capitalize(), "weight": w} for c, w in weights.items()],
        "tiers": [{"id": t, "label": TIER_INFO.get(t, {}).get("label", t), "blurb": TIER_INFO.get(t, {}).get("blurb"),
                   "order": i + 1, "role": info.get("role"), **({"gate": info["gate"]} if info.get("gate") else {})}
                  for i, (t, info) in enumerate(tiers.items())],
        "harnesses": [{"id": h, "label": h, "modes": [m for m in MODES if h in MODE_HARNESSES[m]]} for h in AGENTS],
        "tasks": tasks,
    }


# --------------------------------------------------------------------------
# Publishing
# --------------------------------------------------------------------------

class Publisher:
    """Adds records to a format-3 folder, never rewriting one already there."""

    def __init__(self, to: Path, outputs: Path, dry_run: bool = False):
        self.to, self.outputs, self.dry_run = to, outputs, dry_run
        self.counts = {"runs": 0, "scores": 0, "status": 0, "catalogs": 0, "corrections": 0, "outputs": 0, "invalid": 0}
        self.errors: list[str] = []
        self.skipped: list[str] = []
        self.added_corrections: list[str] = []
        self.runs = {p.stem for p in (to / "runs").glob("*/*.json")}
        self.scores = {p.name for p in (to / "scores").glob("*/*.json")}

    def _write(self, kind: str, path: Path, data) -> bool:
        found = record_problems(kind, data)
        if found:
            self.errors.append(f"{path.relative_to(self.to)}: " + "; ".join(found[:5]))
            self.counts["invalid"] += 1
            return False
        if not self.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Plain UTF-8, not \u escapes: Jekyll parses data files with a YAML parser that rejects escaped emoji
            path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return True

    def add(self, record: dict, output: str | None, score_records: list[dict], status: list[dict]) -> None:
        uuid, folder = record["run_uuid"], month(record)
        if uuid not in self.runs:
            if output and not self.dry_run:
                self.outputs.mkdir(parents=True, exist_ok=True)
                (self.outputs / f"{uuid}.txt").write_text(output, encoding="utf-8")
                self.counts["outputs"] += 1
            if self._write("run", self.to / "runs" / folder / f"{uuid}.json", record):
                self.runs.add(uuid)
                self.counts["runs"] += 1
        for score in score_records:
            name = score_name(score)
            if name not in self.scores and self._write("score", self.to / "scores" / folder / name, published_score(score)):
                self.scores.add(name)
                self.counts["scores"] += 1
        if status:
            path = self.to / "status" / f"{uuid}.json"
            have = runrecord.read_json(path) or []
            # Append-only: only entries past what's published are added
            if len(status) > len(have) and status[:len(have)] == have and self._write("status", path, status):
                self.counts["status"] += len(status) - len(have)

    def add_catalogs(self, suites_dir: Path | None = None) -> None:
        names = suites.names(suites_dir)
        for name in names:
            path = self.to / "catalog" / f"{name}.json"
            data = catalog(name, suites_dir)
            old = runrecord.read_json(path)
            # A past suite's catalog never changes, except its status when a newer suite is cut; the latest one follows task names and summaries
            if old is None or (name == names[-1] and old != data) or (old != data and old["suite"]["status"] != data["suite"]["status"]):
                if self._write("catalog", path, data):
                    self.counts["catalogs"] += 1

    def add_corrections(self, source: Path | None = None) -> None:
        """Append to the bundle's corrections.json, never rewrite it.

        The published corrections belong to the bundle: the dashboard owns that file once it's live and
        entries are added there, so writing this checkout's corrections.yaml whole would delete them.
        Only entries the bundle doesn't have yet are added, and nothing already there is touched.
        """
        path = self.to / CORRECTIONS_FILE
        exists = path.exists()
        have = runrecord.read_json(path) if exists else None
        if exists and have is None:
            self.errors.append(f"{CORRECTIONS_FILE}: not valid JSON; left as it is")
            self.counts["invalid"] += 1
            return
        merged, added = merge_corrections(have, corrections(source))
        if not added:
            return
        if self._write("corrections", path, merged):
            self.counts["corrections"] += 1
            self.added_corrections += added


def merge_corrections(have: dict | None, want: dict) -> tuple[dict, list[str]]:
    """`want`'s entries appended to `have` without changing what `have` already says.

    Returns the record to write and what would be added, named so a publish can report it. Entries
    are identified by a model's `base` and a publisher mapping's `from`; `have` keeps its own record
    and format fields, since the bundle may be newer than this checkout.
    """
    if have is None:
        added = [f"model {m['base']}" for m in want["models"]] + [f"publisher {p['from']}" for p in want["publishers"]]
        return want, added
    models, bases = list(have.get("models") or []), {m["base"] for m in have.get("models") or []}
    publishers, froms = list(have.get("publishers") or []), {p["from"] for p in have.get("publishers") or []}
    added = []
    for m in want["models"]:
        if m["base"] not in bases:
            models.append(m)
            bases.add(m["base"])
            added.append(f"model {m['base']}")
    for p in want["publishers"]:
        if p["from"] not in froms:
            publishers.append(p)
            froms.add(p["from"])
            added.append(f"publisher {p['from']}")
    return ({**have, "models": models, "publishers": publishers} if added else have), added


def corrections_gap_warnings(to: Path) -> list[str]:
    """Corrections this checkout has that the bundle lacks: a publish appends them, a check should say so.

    The reverse (entries the bundle has and this checkout doesn't) is normal, not a warning: the
    dashboard owns the published file and adds its own corrections there.
    """
    have = runrecord.read_json(to / CORRECTIONS_FILE) or {}
    _, added = merge_corrections(have, corrections())
    return [f"corrections.yaml has {len(added)} entries {CORRECTIONS_FILE} lacks (a publish appends them): "
            + ", ".join(added[:8])] if added else []


def corrections(source: Path | None = None) -> dict:
    """The corrections record: corrections.yaml as published (docs/bundle-format.md#corrections)."""
    import yaml
    data = yaml.safe_load((source or CORRECTIONS_SOURCE).read_text(encoding="utf-8")) or {}
    return {"record": "corrections", "format_version": runrecord.FORMAT_VERSION,
            "models": data.get("models") or [], "publishers": data.get("publishers") or []}


def harness_problem(meta: dict) -> str | None:
    """Why a run's harness can't count for its task's mode (chat: direct; agentic: opencode, pi), if it can't."""
    from crucible.taxonomy import harness_problem as problem
    try:
        task = workspace.load_task(meta["task"]["id"])
    except FileNotFoundError:
        return None
    return problem(task, (meta.get("harness") or {}).get("id"))


def add_run(pub: Publisher, run_dir: Path, include_status: bool = True) -> None:
    """Publish one local run into an existing staging bundle."""
    meta = runrecord.read(run_dir)
    if not meta.get("run_uuid"):
        pub.errors.append(f"{run_dir}: no run_uuid (run `crucible migrate`)")
        return
    problem = harness_problem(meta)
    if problem:
        pub.skipped.append(f"{meta.get('run_path') or run_dir.name}: {problem}")
        return
    output = checks.final_answer(run_dir) or None
    meta = {**meta, "metrics": {**(meta.get("metrics") or {}), **derived_metrics(run_dir, meta)}}
    pub.add(published_run(meta, output), output, runrecord.scores(run_dir),
            runrecord.statuses(run_dir) if include_status else [])


def publish(runs_dir: Path, to: Path, outputs: Path, dry_run: bool = False) -> Publisher:
    runrecord.require_migrated(runs_dir)
    pub = Publisher(to, outputs, dry_run)
    for run_dir in runrecord.run_dirs(runs_dir):
        add_run(pub, run_dir)
    pub.add_catalogs()
    pub.add_corrections()
    return pub


def check_folder(to: Path, outputs: Path | None = None) -> list[str]:
    """Every problem in a format-3 folder: schema, file names, and run content hashes."""
    found = []
    corrections = to / CORRECTIONS_FILE
    if corrections.exists():
        found += [f"{CORRECTIONS_FILE}: {p}" for p in record_problems("corrections", runrecord.read_json(corrections))]
    for kind, pattern in (("catalog", "catalog/*.json"), ("run", "runs/*/*.json"), ("score", "scores/*/*.json"),
                          ("status", "status/*.json")):
        for path in sorted(to.glob(pattern)):
            rel = path.relative_to(to)
            data = runrecord.read_json(path)
            if data is None:
                found.append(f"{rel}: not valid JSON")
                continue
            problems_here = record_problems(kind, data)
            if kind == "run" and unverifiable(data):
                # Published before every record was hashed, without an output: nothing to check it against
                problems_here = [p for p in problems_here if not p.startswith("$.provenance.content_hash:")]
            found += [f"{rel}: {p}" for p in problems_here]
            if kind == "run" and unverifiable(data):
                if data.get("run_uuid") != path.stem:
                    found.append(f"{rel}: file name isn't its run_uuid")
            elif kind == "run":
                if data.get("run_uuid") != path.stem:
                    found.append(f"{rel}: file name isn't its run_uuid")
                ref = data.get("output_ref")
                output = None
                if ref and outputs is not None:
                    out_path = outputs / Path(ref).name
                    if not out_path.exists():
                        found.append(f"{rel}: output {ref} is missing")
                        continue
                    output = out_path.read_text(encoding="utf-8")
                if outputs is not None or not ref:
                    if (data.get("provenance") or {}).get("content_hash") != content_hash(data, output):
                        found.append(f"{rel}: content hash doesn't match (the record or its output was edited)")

            elif kind == "score" and path.name != score_name(data):
                found.append(f"{rel}: file name doesn't match its run_uuid, rubric version and method")
    return found


def unverifiable(run: dict) -> bool:
    """A run published with no content hash and no output: written before publish hashed every record
    (a format-2 bundle converted by an older `crucible migrate`, or an early 3.x publish). There's
    nothing to check it against. Runs are never edited, so these stay; `--check` lists every one as a
    warning instead of failing, so a stripped hash is still visible. A record with a hash that doesn't
    match, or with an output and no hash, is still an error."""
    prov = run.get("provenance") or {}
    return not run.get("output_ref") and not prov.get("content_hash")


def unverifiable_warnings(to: Path) -> list[str]:
    found = sorted(str(p.relative_to(to)) for p in to.glob("runs/*/*.json") if unverifiable(runrecord.read_json(p) or {}))
    return [f"{len(found)} runs have no output and no content hash (published before records were hashed), "
            "so they can't be verified: "
            + ", ".join(Path(f).stem[:8] for f in found)] if found else []


def base_warnings(to: Path) -> list[str]:
    """Published bases that look unnormalized and that the corrections file doesn't fix: one line per
    base, with how many runs carry it. Warnings, never errors: published runs can't be edited."""
    fixed = {m["base"] for m in (runrecord.read_json(to / CORRECTIONS_FILE) or {}).get("models", [])}
    seen: dict[str, int] = {}
    for path in to.glob("runs/*/*.json"):
        base = ((runrecord.read_json(path) or {}).get("model") or {}).get("base")
        if base and base not in fixed and unnormalized(base):
            seen[base] = seen.get(base, 0) + 1
    return [f"model.base {b!r} ({n} runs): {', '.join(unnormalized(b))}; add it to the bundle's corrections.json"
            for b, n in sorted(seen.items())]


def unnormalized(base: str) -> list[str]:
    """Why a recorded base doesn't look like <maker>/<model>, if it doesn't."""
    cleaned, fmt, quant, publisher = runrecord.clean_base_model(base)
    issues = []
    if publisher:
        issues.append(f"packager prefix '{publisher}'")
    if fmt or quant:
        issues.append("format or quant tag in the name")
    if base.startswith("~"):
        issues.append("OpenRouter '~' alias prefix")
    if base.endswith(":free") or base.endswith("-free"):
        issues.append("provider tier suffix")
    if "/" not in (cleaned or "") and not publisher:
        issues.append("no maker")
    return issues


def default_outputs(to: Path) -> Path:
    """Use bundle/outputs, with a compatibility path for legacy Jekyll bundles."""
    return to.parent.parent / "crucible-data" / "outputs" if to.parent.name == "_data" else to / "outputs"


# --------------------------------------------------------------------------
# Importing another bundle (USB -> dashboard)
# --------------------------------------------------------------------------

# A bundle's records: what's copied. corrections.json isn't (it comes from corrections.yaml, see
# `add_corrections`), and neither is the bundle's README.
IMPORT_KINDS = (("catalog", "catalog/*.json"), ("run", "runs/*/*.json"), ("score", "scores/*/*.json"))
COUNT_KEY = {"catalog": "catalogs", "run": "runs", "score": "scores"}


class Importer:
    """Copies the records `to` is missing from another format-3 folder, and nothing else.

    Published records are never edited, so a record already at the destination is kept as it is, even
    when the source has different bytes (a rescore, or a metric added when it was published). Only
    whole files the destination doesn't have are copied, each validated against its schema first, so
    importing twice adds nothing. Status records are the one exception: they're append-only, so the
    source's extra entries are appended after the ones already published.
    """

    def __init__(self, source: Path, to: Path, outputs: Path, dry_run: bool = False):
        self.source, self.to, self.outputs, self.dry_run = source, to, outputs, dry_run
        self.source_outputs = default_outputs(source)
        self.counts = {"runs": 0, "scores": 0, "status": 0, "catalogs": 0, "outputs": 0, "invalid": 0}
        self.identical = 0
        self.conflicts: list[str] = []      # same path, different bytes: the published copy wins
        self.duplicates: list[str] = []     # a run_uuid already published under another month folder
        self.errors: list[str] = []
        self.published = {p.stem: p for p in (to / "runs").glob("*/*.json")}

    def add_records(self, kind: str, pattern: str) -> None:
        for src in sorted(self.source.glob(pattern)):
            rel = src.relative_to(self.source)
            dst = self.to / rel
            wanted = src.read_bytes()
            if dst.exists():
                if dst.read_bytes() == wanted:
                    self.identical += 1
                else:
                    self.conflicts.append(str(rel))
                continue
            if kind == "run" and src.stem in self.published:
                self.duplicates.append(f"{rel} (already published as {self.published[src.stem].relative_to(self.to)})")
                continue
            data = runrecord.read_json(src)
            found = record_problems(kind, data) if data is not None else [f"{rel}: not valid JSON"]
            if found:
                self.errors.append(f"{rel}: " + "; ".join(found[:5]))
                self.counts["invalid"] += 1
                continue
            # A run is only importable with the exact output its content hash covers, and an output
            # already published is never replaced
            if kind == "run" and data.get("output_ref"):
                name = Path(data["output_ref"]).name
                src_out = self.source_outputs / name
                dst_out = self.outputs / name
                if not src_out.exists():
                    self.errors.append(f"{rel}: output {data['output_ref']} is missing from {self.source}")
                    self.counts["invalid"] += 1
                    continue
                if dst_out.exists() and dst_out.read_bytes() != src_out.read_bytes():
                    self.conflicts.append(f"{rel} (its output differs: {data['output_ref']})")
                    continue
            if not self.dry_run:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(wanted)
                if kind == "run" and data.get("output_ref"):
                    name = Path(data["output_ref"]).name
                    if not (self.outputs / name).exists():
                        self.outputs.mkdir(parents=True, exist_ok=True)
                        (self.outputs / name).write_bytes((self.source_outputs / name).read_bytes())
                        self.counts["outputs"] += 1
            self.counts[COUNT_KEY[kind]] += 1
            if kind == "run":
                self.published[src.stem] = dst

    def add_status(self) -> None:
        folder = self.source / "status"
        if not folder.is_dir():
            return
        for src in sorted(folder.glob("*.json")):
            rel = src.relative_to(self.source)
            dst = self.to / rel
            wanted = runrecord.read_json(src)
            have = runrecord.read_json(dst) if dst.exists() else None
            if wanted is None:
                self.errors.append(f"{rel}: not valid JSON")
                self.counts["invalid"] += 1
                continue
            if have is None:
                found = record_problems("status", wanted)
                if found:
                    self.errors.append(f"{rel}: " + "; ".join(found[:5]))
                    self.counts["invalid"] += 1
                    continue
                if not self.dry_run:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(src.read_bytes())
                self.counts["status"] += len(wanted)
            elif wanted == have or (len(wanted) <= len(have) and have[:len(wanted)] == wanted):
                self.identical += 1
            elif len(wanted) > len(have) and wanted[:len(have)] == have:
                # Append-only, like a publish: the extra invalidations happened after the published ones
                found = record_problems("status", wanted)
                if found:
                    self.errors.append(f"{rel}: " + "; ".join(found[:5]))
                    self.counts["invalid"] += 1
                    continue
                if not self.dry_run:
                    dst.write_text(json.dumps(wanted, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
                self.counts["status"] += len(wanted) - len(have)
            else:
                self.conflicts.append(f"{rel} (its status entries aren't a continuation of the published ones)")

    def add_outputs(self) -> None:
        """Outputs no run references are never read, so only a published run's output is copied."""
        if not self.source_outputs.is_dir():
            return
        for src in sorted(self.source_outputs.glob("*.txt")):
            if src.stem not in self.published or (self.outputs / src.name).exists():
                continue
            if not self.dry_run:
                self.outputs.mkdir(parents=True, exist_ok=True)
                (self.outputs / src.name).write_bytes(src.read_bytes())
            self.counts["outputs"] += 1


def import_from(source: Path, to: Path, outputs: Path | None = None, dry_run: bool = False) -> Importer:
    """Copy the records `to` is missing from the format-3 bundle at `source`."""
    if not (source / "runs").is_dir():
        raise SystemExit(f"{source} isn't a format-3 bundle (no runs/ folder)")
    imp = Importer(source, to, outputs or default_outputs(to), dry_run)
    for kind, pattern in IMPORT_KINDS:
        imp.add_records(kind, pattern)
    imp.add_status()
    imp.add_outputs()
    return imp


def main() -> None:
    parser = argparse.ArgumentParser(prog="crucible publish", description=__doc__.splitlines()[0])
    parser.add_argument("--to", type=Path, help="The results bundle (default: CRUCIBLE_PUBLISH_DIR, else "
                                                "../crucible-dashboard/bundle)")
    parser.add_argument("--outputs", type=Path, help="Where full outputs go (default: outputs/ inside the bundle, or the legacy Jekyll outputs directory)")
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--dry-run", action="store_true", help="Say what would be added; write nothing")
    parser.add_argument("--check", type=Path, metavar="DIR", help="Only validate a published folder and its content hashes")
    parser.add_argument("--import-from", type=Path, metavar="DIR",
                        help="Copy records this folder is missing from another format-3 bundle (USB -> dashboard). "
                             "Never overwrites a record already published; use with --to and --dry-run")
    args = parser.parse_args()

    if args.check:
        found = check_folder(args.check, args.outputs or default_outputs(args.check))
        print("\n".join(found[:50]) if found else f"{args.check} is a valid format-3 folder.")
        warnings = unverifiable_warnings(args.check) + base_warnings(args.check) + corrections_gap_warnings(args.check)
        if warnings:
            print("Warnings (not errors):\n  " + "\n  ".join(warnings))
        sys.exit(1 if found else 0)

    folder = args.to or next((d for d in DEFAULT_DIRS if d.parent.exists()), None)
    if folder is None:
        sys.exit("No data folder found; pass --to <dashboard>/bundle (or set CRUCIBLE_PUBLISH_DIR).")

    if args.import_from:
        imp = import_from(args.import_from, folder, args.outputs or default_outputs(folder), args.dry_run)
        c = imp.counts
        verb = "Would import" if args.dry_run else "Imported"
        print(f"{verb} {c['runs']} runs, {c['scores']} scores, {c['status']} status entries, "
              f"{c['catalogs']} catalogs, {c['outputs']} outputs from {args.import_from} into {folder}; "
              f"{imp.identical} already there, {len(imp.conflicts)} conflicting (kept the published copy)")
        if imp.duplicates:
            print(f"Skipped {len(imp.duplicates)} runs already published under another month folder:\n  "
                  + "\n  ".join(imp.duplicates[:10]))
        if imp.conflicts:
            print("Conflicting records (not imported, the published copy stays):\n  "
                  + "\n  ".join(imp.conflicts[:10]))
        if imp.errors:
            print("Not imported (invalid):\n  " + "\n  ".join(imp.errors[:30]))
            sys.exit(1)
        sys.exit(0)
    pub = publish(args.runs, folder, args.outputs or default_outputs(folder), args.dry_run)
    c = pub.counts
    verb = "Would add" if args.dry_run else "Added"
    print(f"{verb} {c['runs']} runs, {c['scores']} score records, {c['status']} status records, "
          f"{c['catalogs']} catalogs, {c['corrections']} corrections files to {folder}; {c['outputs']} outputs")
    if pub.skipped:
        print(f"Skipped {len(pub.skipped)} runs through a harness their mode doesn't use (kept in {args.runs}/):\n  "
              + "\n  ".join(pub.skipped[:30]))
    if pub.added_corrections:
        print(f"Appended {len(pub.added_corrections)} corrections the bundle didn't have (existing entries kept):\n  "
              + "\n  ".join(pub.added_corrections[:10]))
    if pub.errors:
        print("Not written (invalid):\n  " + "\n  ".join(pub.errors[:30]))
        sys.exit(1)


if __name__ == "__main__":
    main()
