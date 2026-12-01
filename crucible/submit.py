"""Package selected local runs for the dashboard's GitHub issue form."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from crucible import bundle, runrecord

FORM_URL = "https://github.com/schaferandrew/crucible-dashboard/issues/new?template=submit-results.yml"
MAX_ZIP_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_MEMBER_BYTES = 5 * 1024 * 1024
MAX_MEMBERS = 1000
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
MONTH = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")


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
            if uuid in publisher.runs:
                raise ValueError(f"run {uuid} appears in more than one selected folder")
            for score in runrecord.scores(path):
                if (not isinstance(score, dict) or score.get("run_uuid") != uuid or score.get("method") not in {"checks", "hidden_tests"}
                        or type(score.get("rubric_version")) is not int or score["rubric_version"] < 1):
                    raise ValueError(f"{path} has a score with invalid run identity, method, or rubric version")
            bundle.add_run(publisher, path, include_status=False)

        if publisher.errors or publisher.skipped:
            raise ValueError("\n".join(publisher.errors + publisher.skipped))
        if not publisher.counts["runs"]:
            raise ValueError("select at least one run")
        problems = bundle.check_folder(staged, staged / "outputs")
        if problems:
            raise ValueError("\n".join(problems[:10]))

        files = sorted(path for path in staged.rglob("*") if path.is_file())
        sizes = [path.stat().st_size for path in files]
        if len(files) > MAX_MEMBERS or max(sizes) > MAX_MEMBER_BYTES or sum(sizes) > MAX_EXPANDED_BYTES:
            raise ValueError("the selected runs exceed the submission limits. Select fewer runs.")
        archive = Path(temp) / output.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zip_file:
            for path in files:
                zip_file.write(path, path.relative_to(staged).as_posix())
        if archive.stat().st_size > MAX_ZIP_BYTES:
            raise ValueError("the ZIP exceeds 20 MiB. Select fewer runs.")
        # Link only after the ZIP is complete and leave any existing output untouched.
        os.link(archive, output)
        return publisher.counts["runs"]


def select_batch(runs_dir: Path, batch_id: str) -> tuple[list[Path], int]:
    if not UUID.fullmatch(batch_id):
        raise ValueError("Provide a batch UUID printed by crucible run.")
    paths = []
    planned_counts = set()
    for path in runrecord.run_dirs(runs_dir):
        local = runrecord.read(path).get("local")
        batch = local.get("batch") if isinstance(local, dict) else None
        if not isinstance(batch, dict) or batch.get("id") != batch_id:
            continue
        planned = batch.get("planned")
        if type(planned) is not int or planned < 1:
            raise ValueError(f"Invalid batch metadata in {path}.")
        paths.append(path)
        planned_counts.add(planned)
    if not paths:
        raise ValueError(f"No task runs for batch {batch_id} in {runs_dir}.")
    if len(planned_counts) != 1 or len(paths) > max(planned_counts):
        raise ValueError(f"Inconsistent batch metadata for batch {batch_id}.")
    return paths, planned_counts.pop()


def main() -> None:
    parser = argparse.ArgumentParser(prog="crucible submit", description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--batch", help="Batch UUID printed by crucible run.")
    selector.add_argument("--run", type=Path, action="append",
                          help="Local run directory containing meta.json. Repeat to select individual runs.")
    selector.add_argument("--from-directory", type=Path,
                          help="Include every task run under a dedicated crucible run --output directory.")
    parser.add_argument("--runs", type=Path, help="Root to look in for --batch (default: runs).")
    parser.add_argument("--output", type=Path, default=Path("crucible-results.zip"))
    args = parser.parse_args()
    if args.runs and not args.batch:
        parser.error("--runs requires --batch")
    try:
        if args.batch:
            paths, planned = select_batch(args.runs or Path("runs"), args.batch)
            print(f"Batch contains {len(paths)} of {planned} scheduled task runs.")
        elif args.from_directory:
            paths = runrecord.run_dirs(args.from_directory)
        else:
            paths = args.run
        count = package(paths, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Packaged {count} runs in {args.output.resolve()}")
    print("Review the ZIP before attaching it. The GitHub issue and attachment are public.")
    print(FORM_URL)
