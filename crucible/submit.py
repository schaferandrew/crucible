"""Package selected local runs for the dashboard's GitHub issue form."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from crucible import bundle, registry, runrecord, submission_evidence, workspace

FORM_URL = "https://github.com/schaferandrew/crucible-dashboard/issues/new?template=submit-results.yml"
MAX_ZIP_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_MEMBER_BYTES = 5 * 1024 * 1024
MAX_MEMBERS = 1000
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
MONTH = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def default_output(run_dirs: list[Path], batch_id: str | None = None) -> Path:
    models, quants, dates = set(), set(), set()
    for path in run_dirs:
        meta = runrecord.read(path)
        model = meta.get("model")
        if not isinstance(model, dict):
            model = {}
        models.add(registry.slug(model.get("base") or model.get("id") or "") or "unknown-model")
        quants.add(registry.slug(model.get("quant") or "") or "unknown-quant")
        started = meta.get("started_at")
        if isinstance(started, str) and DATE.fullmatch(started[:10]):
            dates.add(started[:10])

    model_name = next(iter(models)) if len(models) == 1 else "mixed-models"
    quant = next(iter(quants)) if len(quants) == 1 else "mixed-quants"
    date = min(dates, default="unknown-date")
    batch_suffix = f"-{batch_id[:8]}" if batch_id else ""
    return Path("submissions") / f"crucible-results-{model_name[:96]}-{date}-{quant[:32]}{batch_suffix}.zip"


def package(run_dirs: list[Path], output: Path) -> int:
    if output.suffix != ".zip":
        raise ValueError("the output file must end in .zip")
    if output.exists():
        raise FileExistsError(f"{output} already exists")

    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "bundle"
        publisher = bundle.Publisher(staged, staged / "outputs")
        for path in dict.fromkeys(run.resolve() for run in run_dirs):
            meta = runrecord.read(path)
            uuid = meta.get("run_uuid")
            started = meta.get("started_at")
            if not isinstance(uuid, str) or not UUID.fullmatch(uuid) or not isinstance(started, str) or not MONTH.fullmatch(started[:7]):
                raise ValueError(f"{path} needs a format-3 run with a valid UUID and start month")
            if uuid in publisher.entries:
                raise ValueError(f"run {uuid} appears in more than one selected folder")
            for score in runrecord.scores(path):
                if (not isinstance(score, dict) or score.get("run_uuid") != uuid or score.get("method") not in {"checks", "hidden_tests"}
                        or type(score.get("rubric_version")) is not int or score["rubric_version"] < 1):
                    raise ValueError(f"{path} has a score with invalid run identity, method, or rubric version")
            bundle.add_run(publisher, path, include_status=False)
            prompt = workspace.load_task(meta["task"]["id"])
            submission_evidence.collect(path, prompt, Path(temp) / "evidence" / uuid)

        if publisher.errors or publisher.skipped:
            raise ValueError("\n".join(publisher.errors + publisher.skipped))
        if not publisher.counts["runs"]:
            raise ValueError("select at least one run")
        problems = bundle.check_folder(staged, staged / "outputs")
        if problems:
            raise ValueError("\n".join(problems[:10]))

        files = sorted(path for path in staged.rglob("*") if path.is_file())
        evidence_root = Path(temp) / "evidence"
        evidence = sorted(path for path in evidence_root.rglob("*") if path.is_file())
        sizes = [path.stat().st_size for path in files + evidence]
        if len(sizes) > MAX_MEMBERS or max(sizes) > MAX_MEMBER_BYTES or sum(sizes) > MAX_EXPANDED_BYTES:
            raise ValueError("the selected runs exceed the submission limits. Select fewer runs.")
        archive = Path(temp) / output.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zip_file:
            for path in files:
                zip_file.write(path, path.relative_to(staged).as_posix())
            for path in evidence:
                zip_file.write(path, path.relative_to(Path(temp)).as_posix())
        if archive.stat().st_size > MAX_ZIP_BYTES:
            raise ValueError("the ZIP exceeds 20 MiB. Select fewer runs.")
        # Link only after the ZIP is complete and leave any existing output untouched.
        os.link(archive, output)
        return publisher.counts["runs"]


def batch_records(runs_dir: Path) -> Iterator[tuple[Path, dict, dict]]:
    for path in runrecord.run_dirs(runs_dir):
        record = runrecord.read_json(path / "meta.json")
        if not isinstance(record, dict) or record.get("record") != "run":
            continue
        local = record.get("local")
        batch = local.get("batch") if isinstance(local, dict) else None
        if isinstance(batch, dict) and isinstance(batch.get("id"), str) and UUID.fullmatch(batch["id"]):
            yield path, batch, record


def planned_count(records: list[tuple[Path, dict, dict]]) -> int | None:
    counts = [batch.get("planned") for _, batch, _ in records]
    if any(type(count) is not int or count < len(records) for count in counts):
        return None
    return counts[0] if len(set(counts)) == 1 else None


def select_batch(runs_dir: Path, batch_id: str) -> tuple[list[Path], int]:
    if not UUID.fullmatch(batch_id):
        raise ValueError("Provide a batch UUID printed by crucible run.")
    records = [entry for entry in batch_records(runs_dir) if entry[1]["id"] == batch_id]
    if not records:
        raise ValueError(f"No task runs for batch {batch_id} in {runs_dir}.")
    planned = planned_count(records)
    if planned is None:
        raise ValueError(f"Inconsistent batch metadata for batch {batch_id}.")
    return [path for path, _, _ in records], planned


def list_batches(runs_dir: Path) -> list[dict]:
    """Summarize local batches newest first, including partially recorded batches."""
    groups = defaultdict(list)
    for entry in batch_records(runs_dir):
        groups[entry[1]["id"]].append(entry)

    summaries = []
    for batch_id, records in groups.items():
        models, tasks, harnesses, reasoning = set(), set(), set(), set()
        starts, latest = [], []
        for _, _, record in records:
            model, task, harness = (record.get(key) or {} for key in ("model", "task", "harness"))
            models.add(model.get("id") or model.get("base") or "unrecorded")
            tasks.add(task.get("id") or "unrecorded")
            harnesses.add(harness.get("id") or "unrecorded")
            reasoning.add((model.get("reasoning") or {}).get("requested") or "default")
            if isinstance(record.get("started_at"), str):
                starts.append(record["started_at"])
            timestamp = record.get("ended_at") or record.get("started_at")
            if isinstance(timestamp, str):
                latest.append(timestamp)

        planned = planned_count(records)
        summaries.append({
            "id": batch_id,
            "models": sorted(models),
            "harnesses": sorted(harnesses),
            "reasoning": sorted(reasoning),
            "task_ids": sorted(tasks),
            "recorded": len(records),
            "planned": planned,
            "started_at": min(starts, default=None),
            "last_run_at": max(latest, default=None),
        })

    return sorted(summaries, key=lambda summary: (summary["last_run_at"] or "", summary["id"]), reverse=True)


def print_batches(batches: list[dict], runs_dir: Path, as_json: bool) -> None:
    if as_json:
        print(json.dumps(batches, indent=2))
    elif not batches:
        print(f"No recorded batches in {runs_dir}.")
    else:
        for batch in batches:
            count = f"{batch['recorded']}/{batch['planned'] or '?'} task runs"
            started = batch["started_at"] or "start time unrecorded"
            print(f"{batch['id']}  {', '.join(batch['models'])}  {count}  {started}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="crucible submit", description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--batch", help="Batch UUID printed by crucible run.")
    selector.add_argument("--list-batches", action="store_true", help="List local batches and their task coverage.")
    selector.add_argument("--run", type=Path, action="append",
                          help="Local run directory containing meta.json. Repeat to select individual runs.")
    selector.add_argument("--from-directory", type=Path,
                          help="Include every task run under a dedicated crucible run --output directory.")
    parser.add_argument("--runs", type=Path, help="Root for batch selection or listing (default: runs).")
    parser.add_argument("--json", action="store_true", help="Print machine-readable output with --list-batches.")
    parser.add_argument("--output", type=Path, help="ZIP path (default: a filename under submissions/).")
    args = parser.parse_args()
    if args.runs and not (args.batch or args.list_batches):
        parser.error("--runs requires --batch or --list-batches")
    if args.json and not args.list_batches:
        parser.error("--json requires --list-batches")
    if args.list_batches:
        runs_dir = args.runs or Path("runs")
        print_batches(list_batches(runs_dir), runs_dir, args.json)
        return
    try:
        if args.batch:
            paths, planned = select_batch(args.runs or Path("runs"), args.batch)
            print(f"Batch contains {len(paths)} of {planned} scheduled task runs.")
        elif args.from_directory:
            paths = runrecord.run_dirs(args.from_directory)
        else:
            paths = args.run
        output = args.output or default_output(paths, args.batch)
        if args.output is None:
            output.parent.mkdir(exist_ok=True)
        count = package(paths, output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Packaged {count} runs in {output.resolve()}")
    print("Review the ZIP before attaching it. The GitHub issue and attachment are public.")
    print(FORM_URL)
