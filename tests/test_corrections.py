"""Correction fragments: add, validate, aggregate (newest wins, nothing deleted)."""
import json
from pathlib import Path

from crucible import corrections


def _fragment(folder: Path, at: str, models=(), publishers=(), name=None):
    folder.mkdir(parents=True, exist_ok=True)
    data = {"record": "correction", "format_version": 1, "at": at,
            "models": list(models), "publishers": list(publishers)}
    (folder / (name or f"{at.replace(':', '').replace('-', '')}-x.json")).write_text(json.dumps(data))


def test_add_writes_a_timestamped_fragment_and_orders_same_second_repeats(tmp_path, monkeypatch):
    monkeypatch.setattr(corrections, "stamp", lambda: "2026-12-01T06:00:00Z")
    class Args:
        to, base, to_base, maker, reason = str(tmp_path), "lfm3-omni-2b@q8_0", "liquid/lfm3-omni-2b", "liquid", "artifact LiquidAI/LFM3-Omni-2B-GGUF"
        publisher = by = note = from_spelling = publisher_to = None
    assert corrections.add(Args) == 0
    (path,) = (tmp_path / "corrections").glob("*.json")
    data = json.loads(path.read_text())
    assert data["at"].endswith("Z") and data["models"][0]["maker"] == "liquid"
    assert path.name.startswith(data["at"].replace("-", "").replace(":", ""))
    # A second add in the same second gets its own file: never an overwrite
    for index in range(2, 12):
        Args.reason = f"revision {index}"
        assert corrections.add(Args) == 0
    fragments, found = corrections.load_fragments(tmp_path / "corrections")
    assert not found
    assert len(fragments) == 11
    assert corrections.aggregate(fragments)["models"][0]["reason"] == "revision 11"


def test_two_fragments_never_collide_and_the_newest_wins(tmp_path):
    folder = tmp_path / "corrections"
    _fragment(folder, "2026-12-01T06:00:00Z", name="a.json",
              models=[{"base": "x", "to_base": "m/x", "maker": "m", "reason": "first"}])
    _fragment(folder, "2026-12-01T07:00:00Z", name="b.json",
              models=[{"base": "x", "to_base": "m/x", "maker": "m", "reason": "second"},
                      {"base": "y", "to_base": "m/y", "maker": "m", "reason": "only here"}])
    fragments, found = corrections.load_fragments(folder)
    assert found == []
    data = corrections.aggregate(fragments)
    by_base = {m["base"]: m for m in data["models"]}
    assert by_base["x"]["reason"] == "second"          # newest wins
    assert set(by_base) == {"x", "y"}                  # nothing deleted


def test_check_names_what_is_wrong(tmp_path):
    folder = tmp_path / "corrections"
    _fragment(folder, "2026-12-01T06:00:00Z", name="bad.json",
              models=[{"base": "x", "to_base": "other/x", "maker": "m", "reason": "maker doesn't match"}])
    (folder / "broken.json").write_text("{not json")
    _, found = corrections.load_fragments(folder)
    assert any("not valid JSON" in p for p in found)
    assert any("is not the start of" in p for p in found)


def test_aggregate_only_rewrites_when_something_changed(tmp_path, capsys):
    class Args:
        bundle, dry_run = str(tmp_path), False
    _fragment(tmp_path / "corrections", "2026-12-01T06:00:00Z",
              models=[{"base": "x", "to_base": "m/x", "maker": "m", "reason": "r"}])
    assert corrections.aggregate_cmd(Args) == 0
    first = (tmp_path / "corrections.json").read_text()
    assert corrections.aggregate_cmd(Args) == 0
    assert (tmp_path / "corrections.json").read_text() == first
    assert "unchanged" in capsys.readouterr().out.splitlines()[-1]
