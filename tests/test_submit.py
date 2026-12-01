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
