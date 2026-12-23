import json
from dataclasses import replace
from threading import Event

import pytest
from test_package_builder import two_songs

from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services import catalog
from rbmanager.services.selection_store import SelectionStore


def test_scan_outcomes(tmp_path, monkeypatch):
    root = tmp_path / "collection"
    root.mkdir()
    for name in ["a", "b", "c", "d", "e"]:
        (root / f"{name}.pkg").write_bytes(two_songs())
    info = catalog.inspect_file(root / "a.pkg")
    warning = ValidationIssue("extra", "Extra file", "songs/extra")
    errors = (
        ValidationIssue("bad", "Invalid", "song.png"),
        ValidationIssue("bad", "Invalid", "song.bak"),
    )

    def inspect(path):
        if path.stem == "b":
            return replace(
                info,
                header={"content_id": "other"},
                validation=ValidationResult(warnings=(warning,)),
            )
        if path.stem == "c":
            return replace(info, validation=ValidationResult(errors, (warning,)))
        if path.stem == "e":
            raise PermissionError(str(root / "e.pkg"))
        return info

    monkeypatch.setattr(catalog, "inspect_file", inspect)
    result = catalog.scan(root, Event(), lambda _: None)
    store = SelectionStore(tmp_path / "db")
    result.save(store)
    loaded = catalog.Catalog.load(store)
    path = tmp_path / "report.json"
    loaded.export_report(path)
    report = json.loads(path.read_text())
    assert str(root) not in path.read_text()
    assert report["scanned"] == 5
    assert report["indexed"] == 2
    assert set(report["counts"].values()) == {1}
    assert report["issue_counts"] == {"bad": 2, "extra": 2, "PermissionError": 1}
    assert [issue["path"] for issue in report["packages"][2]["issues"]] == [
        "song.png",
        "song.bak",
        "songs/extra",
    ]
    assert report["packages"][3]["matches"] == "a.pkg"
    with pytest.raises(FileExistsError):
        loaded.export_report(path)
    assert json.loads(path.read_text()) == report


def test_legacy_snapshot(tmp_path):
    store = SelectionStore(tmp_path / "db")
    with store._connect() as db:
        db.execute("CREATE TABLE catalog (id INTEGER PRIMARY KEY, data TEXT)")
        db.execute(
            "INSERT INTO catalog VALUES (1, ?)",
            (json.dumps(dict(root="old", entries=[], notes=["note"])),),
        )
    db.close()
    result = catalog.Catalog.load(store)
    assert result.root == "old"
    assert not result.packages
