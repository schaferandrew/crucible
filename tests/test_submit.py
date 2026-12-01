import json
from zipfile import ZipFile

import pytest

from crucible import submit
from tests.records import run_meta, write_run


def test_package_selected_runs_without_local_data(tmp_path):
    first = write_run(tmp_path / "first", run_meta("capitals-not-largest-city"), "Canberra.")
    archive = tmp_path / "results.zip"
    assert submit.package([first, first], archive) == 1
    with ZipFile(archive) as zip_file:
        paths = zip_file.namelist()
        assert len(paths) == 2
        run = json.loads(zip_file.read(next(path for path in paths if path.startswith("runs/"))))
        assert "local" not in run
        assert zip_file.read(run["output_ref"]) == b"Canberra."
    before = archive.read_bytes()
    with pytest.raises(FileExistsError):
        submit.package([first], archive)
    assert archive.read_bytes() == before


def test_invalid_local_run_leaves_no_zip(tmp_path):
    run = write_run(tmp_path / "run", run_meta("capitals-not-largest-city", run_uuid="../../invalid"))
    archive = tmp_path / "results.zip"
    with pytest.raises(ValueError, match="valid UUID"):
        submit.package([run], archive)
    assert not archive.exists()


def test_batch_packages_only_the_runs_from_one_invocation(tmp_path, monkeypatch, capsys):
    from crucible import plan, runner, runrecord

    batch_id = "11000000-0000-4000-8000-000000000001"
    tasks = ["capitals-not-largest-city", "proofread-custom"]
    sweep = plan.Plan("lmstudio/m", steps=[plan.Step(task, "chat", "writing", "spark", "direct", 60)
                                          for task in tasks])
    runs = tmp_path / "sweep"
    write_run(runs / "m" / tasks[0] / "previous", run_meta(tasks[0]), "Previous invocation.")
    recorded = []

    def fake_run(task, model, watch, timeout, output_dir, harness, reasoning, *, batch):
        assert batch == {"id": batch_id, "planned": 2}
        path = f"m/{task}/current"
        uuid = f"21000000-0000-4000-8000-00000000000{len(recorded)}"
        meta = run_meta(task, model=model, run_uuid=uuid)
        meta["local"]["batch"] = batch
        write_run(output_dir / path, meta, "Synthetic result.")
        recorded.append(uuid)
        return path

    monkeypatch.setattr(runner, "run_single", fake_run)
    assert len(runner.run_plan(sweep, False, runs, batch_id=batch_id)) == 2
    archive = tmp_path / "batch.zip"
    monkeypatch.setattr("sys.argv", ["submit", "--batch", batch_id, "--runs", str(runs), "--output", str(archive)])
    submit.main()
    assert "Batch contains 2 of 2 scheduled task runs." in capsys.readouterr().out
    with ZipFile(archive) as zip_file:
        names = [name for name in zip_file.namelist() if name.startswith("runs/")]
        assert len(names) == 2
        records = [json.loads(zip_file.read(name)) for name in names]
        assert {record["run_uuid"] for record in records} == set(recorded)
        assert all("local" not in record for record in records)

    meta_path = runs / "m" / tasks[1] / "current" / "meta.json"
    meta = runrecord.read_json(meta_path)
    del meta["local"]["batch"]
    runrecord.write_json(meta_path, meta)
    paths, planned = submit.select_batch(runs, batch_id)
    assert len(paths) == 1 and planned == 2
