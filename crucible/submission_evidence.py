"""Collect and replay only inputs used by the pinned submission rubric."""

from __future__ import annotations

import json
import shutil
import stat
import sys
from pathlib import Path, PurePosixPath

from crucible import bundle, checks, graders, runrecord, workspace

SKIP = {*graders.NOT_SOURCE, "__pycache__", ".venv", ".pytest_cache", "coverage",
        ".npmrc", ".pypirc", ".netrc"}


def relative_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or len(value) > 512:
        raise ValueError("Invalid evidence path.")
    path = PurePosixPath(value)
    if (path.is_absolute() or path.as_posix() != value or ".." in path.parts
            or any(ord(char) < 32 or char in "\\:" for char in value)
            or any(part in SKIP or part == ".env" or part.startswith(".env.") for part in path.parts)):
        raise ValueError("Invalid evidence path.")
    return path


def requirements(prompt: dict, *, regression: bool = True) -> tuple[set[PurePosixPath], bool]:
    roots = set()
    tools = False
    for check in prompt.get("checks") or []:
        if check.get("file"):
            roots.add(relative_path(check["file"]))
        if check["type"] == "tool_calls":
            tools = True
        if check["type"] in {"audit_log", "workspace_unchanged"} and check.get("log"):
            roots.add(relative_path(check["log"]))
        if check["type"] == "workspace_unchanged":
            roots.update(map(relative_path, check["paths"]))
    if grader := prompt.get("grader"):
        config = graders.grader_config(grader)
        if not config.get("isolated"):
            raise ValueError("The pinned grader does not support isolated replay.")
        for key in ("artifacts", "unchanged", "regression_tests") if regression else ("artifacts", "unchanged"):
            roots.update(map(relative_path, config.get(key) or []))
        if config.get("own_tests"):
            roots.add(relative_path(config["own_tests"]))
    return roots, tools


def collect(run_dir: Path, prompt: dict, dest: Path) -> None:
    roots, tools = requirements(prompt, regression=False)
    if not roots and not tools:
        return
    directories = set()
    visited = set()

    def snapshot(relative: PurePosixPath) -> None:
        if relative in visited:
            return
        visited.add(relative)
        source = run_dir / "workspace" / relative
        # Refuse any symlink in the path, including a live per-run workspace link.
        if any((run_dir / "workspace" / parent).is_symlink() for parent in (relative, *relative.parents)):
            raise ValueError("Workspace evidence contains a symbolic link.")
        try:
            mode = source.stat().st_mode
        except FileNotFoundError:
            return
        if stat.S_ISDIR(mode):
            if relative.parts:
                directories.add(relative.as_posix())
            for child in sorted(source.iterdir()):
                if child.name in SKIP or child.name == ".env" or child.name.startswith(".env."):
                    continue
                snapshot(relative_path((relative / child.name).as_posix()))
        elif stat.S_ISREG(mode):
            target = dest / "workspace" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        else:
            raise ValueError("Workspace evidence must be regular files or directories.")

    if roots:
        if not (run_dir / "workspace").is_dir():
            raise ValueError("The original workspace is required to package this run.")
        for root in sorted(roots):
            snapshot(root)
        if grader := prompt.get("grader"):
            config = graders.grader_config(grader)
            if config.get("regression_tests"):
                seed = graders.REPOS_DIR / prompt["repo"]
                changed = graders._changed_files(seed, run_dir / "workspace", config["regression_tests"],
                                                 set(config.get("unchanged") or []))
                for path in changed:
                    snapshot(relative_path(path))
    manifest = {"version": 1, "directories": sorted(directories)}
    if tools:
        calls = checks.session_tool_calls(run_dir)
        if calls is None:
            raise ValueError("The original session record is required to package this run.")
        items = [item for check in prompt["checks"] if check["type"] == "tool_calls" for item in check["items"]]
        relevant = []
        for call in calls:
            matches = [item for item in items if checks._is_tool(str(call["name"]), item["tool"])]
            if matches:
                args = {"calendars": sorted(checks._calendar_ids(call["args"]))} if any(
                    item.get("covers") for item in matches) else {}
                relevant.append({"name": str(call["name"]), "args": args})
        manifest["tool_calls"] = relevant
    dest.mkdir(parents=True, exist_ok=True)
    runrecord.write_json(dest / "manifest.json", manifest)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def restore(prompt: dict, evidence: Path | None, run_dir: Path) -> list[dict] | None:
    roots, tools = requirements(prompt)
    if not roots and not tools:
        if evidence is not None:
            raise ValueError("This task does not use verification evidence.")
        return None
    if evidence is None or not (evidence / "manifest.json").is_file():
        raise ValueError("This rubric needs verification evidence. Repackage the original run with the updated CLI.")
    manifest = json.loads((evidence / "manifest.json").read_bytes())
    keys = {"version", "directories"} | ({"tool_calls"} if tools else set())
    if not isinstance(manifest, dict) or manifest.keys() != keys or manifest["version"] != 1:
        raise ValueError("Invalid verification evidence manifest.")
    dirs = manifest["directories"]
    calls = manifest.get("tool_calls")
    if not isinstance(dirs, list) or (tools and (not isinstance(calls, list) or any(
            not isinstance(call, dict) or call.keys() != {"name", "args"}
            or not isinstance(call["name"], str) or not isinstance(call["args"], dict) for call in calls))):
        raise ValueError("Invalid verification evidence manifest.")
    source = evidence / "workspace"
    files = sorted(path for path in source.rglob("*") if path.is_file())
    directories = [relative_path(value) for value in dirs]
    file_paths = [relative_path(path.relative_to(source).as_posix()) for path in files]
    if len(set(directories)) != len(directories) or set(directories) & set(file_paths):
        raise ValueError("Evidence files and directories conflict.")
    for relative in directories + file_paths:
        if not relative.parts or not any(root == relative or root in relative.parents for root in roots):
            raise ValueError("Evidence includes a path outside the pinned rubric.")
    if not roots:
        return calls
    dest = run_dir / "workspace"
    dest.mkdir()
    if any(check["type"] == "workspace_unchanged" for check in prompt.get("checks") or []):
        if prompt.get("repo"):
            workspace._copy_into(workspace.REPOS_DIR / prompt["repo"], dest, contents_only=True)
        for name in workspace.fixture_names(prompt):
            path = workspace.FIXTURES_DIR / name
            if path.exists():
                workspace._copy_into(path, dest)
        workspace._isolate_git(dest)
        for root in sorted(roots):
            _remove(dest / root)
    if any(file in relative.parents for file in file_paths for relative in directories):
        raise ValueError("Evidence files and directories conflict.")
    for relative in directories:
        (dest / relative).mkdir(parents=True, exist_ok=True)
    for source_file, relative in zip(files, file_paths):
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_file, target)
    return calls


def score(record: dict, output: str | None, prompt: dict, evidence: Path | None, run_dir: Path) -> dict:
    calls = restore(prompt, evidence, run_dir)
    runrecord.write_json(run_dir / "meta.json", record)
    (run_dir / "stdout.txt").write_text(output or "", encoding="utf-8")
    results = checks.run_checks(prompt, output or "", run_dir=run_dir, tool_calls=calls)
    grader = graders.run(run_dir, prompt)
    if grader and grader.get("error"):
        raise RuntimeError("The grader could not initialize.")
    checks.save_check_score(run_dir, prompt, results, grader)
    result, = runrecord.scores(run_dir)
    return bundle.published_score(result)


def warm_graders() -> None:
    """Install only trusted, pinned JS dependencies before the container is offline."""
    for path in sorted(graders.GRADERS_DIR.glob("*/grader.yaml")):
        config = graders.grader_config(path.parent.name)
        if config.get("runner") == "pytest":
            continue
        prompt = workspace.load_task(path.parent.name)
        repo = graders.REPOS_DIR / prompt["repo"]
        lock = path.parent / config["lockfile"] if config.get("lockfile") else None
        _, error = graders._cached_node_modules(repo, lock)
        if error:
            raise RuntimeError(error)


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    if sys.argv[1:] == ["warm-graders"]:
        warm_graders()
    else:
        root = Path(sys.argv[1])
        request = json.loads((root / "request.json").read_bytes())
        evidence = root / "evidence"
        with TemporaryDirectory() as folder:
            try:
                reproduced = score(request["record"], request["output"],
                                   workspace.load_task(request["record"]["task"]["id"]),
                                   evidence if evidence.is_dir() else None, Path(folder))
            except ValueError as exc:
                print(json.dumps({"invalid": str(exc)}))
            else:
                print(json.dumps({"score": reproduced}, allow_nan=False))
