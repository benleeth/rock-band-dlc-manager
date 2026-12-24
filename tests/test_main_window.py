import os
import sys
import traceback
from time import monotonic, sleep

import pytest
from test_package_builder import two_songs

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def window(tmp_path_factory, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from rbmanager.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    from PySide6.QtCore import QSettings

    prefs = tmp_path_factory.mktemp("prefs")
    settings = QSettings(str(prefs / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("rbmanager.ui.main_window.QSettings", lambda *_: settings)
    widget = MainWindow(selection_path=prefs / "songs.db")
    widget.show()
    try:
        yield widget
    finally:
        widget.close()
        # Closing requests cooperative cancellation. Keep the parent alive
        # until the worker finishes and its queued completion slot has run.
        for attr in ("export_job", "job"):
            worker = getattr(widget, attr)
            if worker is not None:
                worker.wait()
                app.processEvents()
        app.processEvents()


def wait_for_job(window, attr, timeout):
    from PySide6.QtWidgets import QApplication

    deadline = monotonic() + timeout
    while True:
        QApplication.processEvents()
        worker = getattr(window, attr)
        if worker is None:
            return
        if monotonic() >= deadline:
            stacks = "\n".join(
                f"Thread {tid}\n{''.join(traceback.format_stack(frame))}"
                for tid, frame in sys._current_frames().items()
            )
            pytest.fail(
                f"{attr} timed out after {timeout}s, running={worker.isRunning()}, "
                f"status={window.summary.text()!r}\n{stacks}"
            )
        # Explicitly release the GIL between deliveries of queued Qt signals.
        sleep(0.005)


def wait_for_load(window):
    wait_for_job(window, "job", 5)


def test_selection(window, tmp_path):
    from PySide6.QtCore import Qt

    source = tmp_path / "sample.pkg"
    original = two_songs()
    source.write_bytes(original)
    window.load(source)
    wait_for_load(window)
    assert window.selected_ids() == ("one_v2", "two_v2")
    window.search.setText("ONE")
    window.table.sortItems(0, Qt.SortOrder.DescendingOrder)
    window.master.click()
    assert window.selected_ids() == ("two_v2",)
    window.master.click()
    window.search.clear()
    assert window.selected_ids() == ("one_v2", "two_v2")
    window.search.setText("no matches")
    assert not window.master.isEnabled()
    assert source.read_bytes() == original
    assert list(tmp_path.iterdir()) == [source]


def test_rejection_clears_old_rows(window, tmp_path):
    source = tmp_path / "sample.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    source.write_bytes(b"bad")
    window.load(source)
    wait_for_load(window)
    assert window.selected_ids() == ()
    assert window.notice.text()
    assert window.open_button.isEnabled()


def test_missing(window, tmp_path):
    window.load(tmp_path / "missing.pkg")
    wait_for_load(window)
    assert window.notice.text()
    assert not window.search.isEnabled()


def test_filters_and_selection(window, tmp_path, monkeypatch):
    from dataclasses import replace

    from PySide6.QtCore import Qt

    from rbmanager.ui import main_window

    path = tmp_path / "demo.pkg"
    path.write_bytes(two_songs())
    result = main_window.inspect_file(path)
    songs = (
        replace(result.songs[0], artist="AC/DC", genre="classicrock"),
        replace(result.songs[1], artist="The Test", genre="indierock"),
    )
    monkeypatch.setattr(main_window, "inspect_file", lambda _: replace(result, songs=songs))
    window.load(path)
    wait_for_load(window)
    assert window.table.isColumnHidden(5)
    assert not window.table.wordWrap()
    window.ids.click()
    assert not window.table.isColumnHidden(5)
    window.artist.setCurrentText("AC/DC")
    window.genre.setCurrentText("Indie Rock")
    assert not window.master.isEnabled()
    window.genre.setCurrentText("Classic Rock")
    window.search.setText("classicrock")
    window.master.click()
    assert window.selected_ids() == ("two_v2",)
    assert "15 B" in window.summary.text()
    window.reset.click()
    assert window.master.checkState() == Qt.CheckState.PartiallyChecked
    window.master.click()
    assert window.selected_ids() == ("one_v2", "two_v2")
    window.master.click()
    assert window.selected_ids() == ()
    assert "30 B" in window.summary.text()


def wait_for_export(window):
    wait_for_job(window, "export_job", 10)


def test_filtered_export(window, tmp_path):
    from rbmanager.ui.main_window import inspect_file

    source = tmp_path / "source.pkg"
    original = two_songs()
    source.write_bytes(original)
    window.load(source)
    wait_for_load(window)
    window.search.setText("one")
    window.invert.click()
    window.search.clear()
    window.scope.setCurrentIndex(2)
    assert window.table.isRowHidden(1)
    window.scope.setCurrentIndex(1)
    assert window.table.isRowHidden(0)
    destination = tmp_path / "out.pkg"
    window.start_export(destination)
    wait_for_export(window)
    assert window.export_dialog.isVisible()
    assert window.export_dialog.title.text() == "Export complete"
    assert "1 song " in window.export_dialog.meta.text()
    assert window.export_dialog.folder.isVisible()
    window.export_dialog.action.click()
    assert not window.export_dialog.isVisible()
    assert destination.exists(), window.notice.text()
    rebuilt = inspect_file(destination)
    assert rebuilt.is_valid
    assert [s.identifier for s in rebuilt.songs] == ["two_v2"]
    assert source.read_bytes() == original
    assert set(tmp_path.iterdir()) == {source, destination}


def test_export_protects_existing_file(window, tmp_path):
    source = tmp_path / "source.pkg"
    original = two_songs()
    source.write_bytes(original)
    window.load(source)
    wait_for_load(window)
    window.start_export(source)
    wait_for_export(window)
    assert window.export_dialog.title.text() == "Export failed"
    assert not window.export_dialog.folder.isVisible()
    assert "Already exists" in window.notice.text()
    assert source.read_bytes() == original


def test_export_rejects_changed_source(window, tmp_path):
    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    source.write_bytes(b"changed")
    window.start_export(tmp_path / "out.pkg")
    wait_for_export(window)
    assert "changed" in window.notice.text()
    assert list(tmp_path.iterdir()) == [source]


def test_export_cancel(window, tmp_path, monkeypatch):
    from rbmanager.services import package_export

    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    original = package_export.PackageBuilder.build

    def paused(self, prepared, *, cancel):
        cancel.wait(3)
        return original(self, prepared, cancel=cancel)

    monkeypatch.setattr(package_export.PackageBuilder, "build", paused)
    window.start_export(tmp_path / "out.pkg")
    dialog = window.export_dialog
    assert dialog.isVisible() and dialog.isModal()
    assert dialog.timer.isActive()
    dialog.action.click()
    assert not dialog.action.isEnabled()
    assert dialog.isVisible()
    wait_for_export(window)
    assert dialog.title.text() == "Export cancelled"
    assert not dialog.timer.isActive()
    assert "cancelled" in window.notice.text()
    assert list(tmp_path.iterdir()) == [source]
    assert window.export_button.isEnabled()


def test_restore_in_new_window_after_move(window, tmp_path):
    from rbmanager.ui.main_window import MainWindow

    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    window.search.setText("one")
    window.master.click()
    window.close()
    other = MainWindow(selection_path=window.store.path)
    try:
        other.load(source.rename(tmp_path / "moved.pkg"))
        wait_for_load(other)
        assert other.selected_ids() == ("two_v2",)
    finally:
        other.close()


def test_restore_empty_selection(window, tmp_path):
    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    window.master.click()
    window.load(source)
    wait_for_load(window)
    assert window.selected_ids() == ()
    assert not window.export_button.isEnabled()


def test_import_selection_from_export(window, tmp_path):
    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    window.search.setText("one")
    window.master.click()
    output = tmp_path / "curated.pkg"
    window.start_export(output)
    wait_for_export(window)
    window.export_dialog.action.click()
    window.master.click()
    assert len(window.selected_ids()) == 2
    window.load(output, selection_only=True)
    wait_for_load(window)
    assert window.source == source.resolve()
    assert window.selected_ids() == ("two_v2",)
    window.load(output)
    wait_for_load(window)
    window.master.click()
    window.load(source, selection_only=True)
    wait_for_load(window)
    assert window.selected_ids() == ()
    assert "unchanged" in window.preference_note.text()
    window.load(source)
    wait_for_load(window)
    assert window.selected_ids() == ("two_v2",)


def test_storage_failure(window, tmp_path):
    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.store.path = tmp_path
    window.load(source)
    wait_for_load(window)
    assert len(window.selected_ids()) == 2
    window.master.click()
    assert "memory only" in window.preference_note.text()


def test_catalog(window, tmp_path):
    from PySide6.QtCore import Qt

    from rbmanager.ui.catalog_dialog import CatalogDialog

    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    window.load(source)
    wait_for_load(window)
    window.search.setText("one")
    window.master.click()
    subset = tmp_path / "subset.pkg"
    window.start_export(subset)
    wait_for_export(window)
    window.export_dialog.action.click()
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "copy.PKG").write_bytes(subset.read_bytes())
    (nested / "bad.pkg").write_bytes(b"bad")
    dialog = CatalogDialog(window)
    dialog.changed.connect(window.sync_selection)
    dialog.show()
    dialog.start(tmp_path)
    wait_for_load(dialog)
    assert dialog.table.rowCount() == 3, dialog.path.text()
    assert len(dialog.catalog.notes) == 2
    assert dialog.duplicates == {"two_v2"}
    dialog.scope.setCurrentIndex(1)
    assert "2 of 3 visible" in dialog.summary.text()
    dialog.search.setText("source.pkg")
    assert "1 of 3 visible" in dialog.summary.text()
    row = next(i for i in range(3) if not dialog.table.isRowHidden(i))
    dialog.table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
    assert window.selected_ids() == ()
    dialog.close()
    again = CatalogDialog(window)
    assert again.table.rowCount() == 3
    assert "1 selected" in again.summary.text()
    again.start(tmp_path / "missing")
    wait_for_load(again)
    assert again.table.rowCount() == 3
    again.start(tmp_path)
    again.choose()
    wait_for_load(again)
    assert again.table.rowCount() == 3
    again.close()


def test_compare_filtered_versions(window, tmp_path, monkeypatch):
    from rbmanager.services.catalog import Catalog, Entry
    from rbmanager.ui.catalog_dialog import CatalogDialog
    from rbmanager.ui.compare_dialog import CompareDialog

    rows = [
        Entry(k, str(tmp_path / f"{k}.pkg"), "same", "Song", "Artist", "Album", "rock", "1995")
        for k in ("a", "b", "c")
    ]
    rows.append(Entry("a", rows[0].path, "other", "Other", "Artist", "", "", ""))
    dialog = CatalogDialog(window)
    dialog.display(Catalog(str(tmp_path), rows, []))
    dialog.search.setText("a.pkg")
    dialog.scope.setCurrentIndex(1)
    dialog.table.selectRow(next(i for i in range(4) if not dialog.table.isRowHidden(i)))
    assert dialog.compare.isEnabled()

    def edit(self):
        assert len(self.choices) == 3
        self.choices["a"].setChecked(False)
        self.choices["c"].setChecked(False)
        return accepted

    monkeypatch.setattr(CompareDialog, "exec", edit)
    accepted = False
    dialog.compare.click()
    assert dialog.picks["a"] == {"same", "other"}
    accepted = True
    dialog.compare.click()
    assert dialog.picks == {"a": {"other"}, "b": {"same"}, "c": set()}
    assert window.store.load("a", {"same", "other"}) == {"other"}
    assert window.store.load("c", {"same"}) == set()
    dialog.close()


def test_size_guard_boundary():
    from rbmanager.services.package_export import FAT32_MAX, check_output_size

    check_output_size(4294967295, FAT32_MAX)
    with pytest.raises(ValueError, match="exceeds"):
        check_output_size(4294967296, FAT32_MAX)
    check_output_size(4294967296, None)


def test_size_guard_before_publication(window, tmp_path, monkeypatch):
    from rbmanager.ui import main_window

    source = tmp_path / "source.pkg"
    source.write_bytes(two_songs())
    target = tmp_path / "out.pkg"
    window.guard = True
    monkeypatch.setattr(main_window, "FAT32_MAX", 100)
    window.load(source)
    wait_for_load(window)
    assert "over FAT32" in window.capacity.text()
    window.start_export(target)
    wait_for_export(window)
    assert "exceeds" in window.notice.text()
    assert list(tmp_path.iterdir()) == [source]
    window.export_dialog.action.click()
    window.guard = False
    window.update_counts()
    assert window.capacity.isHidden()
    window.start_export(target)
    wait_for_export(window)
    assert target.exists()


def test_rejected_scan_report(window, tmp_path, monkeypatch):
    import json

    from rbmanager.services.catalog import Catalog
    from rbmanager.ui.catalog_dialog import CatalogDialog
    from rbmanager.ui.scan_report import QFileDialog

    (tmp_path / "valid.pkg").write_bytes(two_songs())
    dialog = CatalogDialog(window)
    dialog.show()
    dialog.start(tmp_path)
    wait_for_load(dialog)
    assert not dialog.report.panel.isVisible()
    bad = tmp_path / "invalid"
    bad.mkdir()
    (bad / "bad.pkg").write_bytes(b"bad")
    dialog.start(bad)
    wait_for_load(dialog)
    assert dialog.report.panel.isVisible()
    assert "bad.pkg" in dialog.report.details.toPlainText()
    assert dialog.table.rowCount() == 2
    assert Catalog.load(window.store).root == str(tmp_path.resolve())
    path = tmp_path / "report.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(path), ""))
    dialog.report.save.click()
    assert json.loads(path.read_text())["counts"]["rejected"] == 1
    dialog.report.toggle.click()
    assert not dialog.report.panel.isVisible()
    dialog.close()


def test_unverified_audio_opt_in(window, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from test_mogg_opt_in import variant

    from rbmanager.ui.catalog_dialog import CatalogDialog
    from rbmanager.ui.main_window import inspect_file

    source = tmp_path / "variant.pkg"
    source.write_bytes(variant())
    window.load(source)
    wait_for_load(window)
    assert window.selected_ids() == ("two_v2",)
    dialog = CatalogDialog(window)
    dialog.start(tmp_path)
    wait_for_load(dialog)
    assert dialog.picks[window.key] == {"two_v2"}
    dialog.close()
    safe = tmp_path / "safe.pkg"
    window.start_export(safe)
    wait_for_export(window)
    window.export_dialog.action.click()
    checked = inspect_file(safe)
    assert checked.is_valid and not checked.song_warnings
    assert [s.identifier for s in checked.songs] == ["two_v2"]
    window.mark(False)
    window.mark(True)
    assert window.selected_ids() == ("two_v2",)
    item = next(
        window.table.item(i, 0) for i in range(2) if "0x0D" in window.table.item(i, 0).toolTip()
    )
    monkeypatch.setattr("rbmanager.ui.main_window.confirm_song", lambda *_: False)
    item.setCheckState(Qt.CheckState.Checked)
    assert window.selected_ids() == ("two_v2",)
    monkeypatch.setattr("rbmanager.ui.main_window.confirm_song", lambda *_: True)
    item.setCheckState(Qt.CheckState.Checked)
    assert len(window.selected_ids()) == 2
    destination = tmp_path / "out.pkg"
    window.start_export(destination)
    wait_for_export(window)
    assert destination.exists()
    window.export_dialog.action.click()
    window.load(destination)
    wait_for_load(window)
    assert set(window.info.song_warnings) == {"one_v2"}


def test_separate_dialog_folders(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    source = tmp_path / "Desktop" / "PS3" / "1 & 2 DLC"
    destination = tmp_path / "Downloads" / "curated"
    source.mkdir(parents=True)
    destination.mkdir(parents=True)
    first = source / "first.pkg"
    second = source / "second.pkg"
    first.write_bytes(two_songs())
    second.write_bytes(two_songs())
    output = destination / "first-curated.pkg"
    starts = []
    choices = iter([str(first), str(output), "", str(second), "", ""])

    def dialog(_parent, _title, start, *_args, **_kwargs):
        starts.append(start)
        return next(choices), ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", dialog)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", dialog)
    window.choose()
    wait_for_load(window)
    window.save()
    wait_for_export(window)
    assert output.exists()
    window.export_dialog.action.click()
    window.choose_selection()
    window.choose()
    wait_for_load(window)
    window.save()
    window.choose()
    assert starts[1:] == [
        str(source / "first-curated.pkg"),
        str(destination),
        str(source),
        str(destination / "second-curated.pkg"),
        str(source),
    ]


def test_missing_dialog_folder_falls_back(window, tmp_path):
    window.settings.setValue("folders/source", str(tmp_path / "deleted"))
    assert window._folder("folders/source", tmp_path) == tmp_path
