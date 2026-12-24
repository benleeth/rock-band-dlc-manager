"""Inspect packages, select songs and export a verified package."""

import sqlite3
from collections import Counter
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QSettings, QSignalBlocker, QStandardPaths, Qt, QThread, Slot
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.catalog import inspect_file
from rbmanager.services.package_export import FAT32_MAX
from rbmanager.services.selection_store import SelectionStore, imported_ids, selection_key
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.ui.catalog_dialog import CatalogDialog
from rbmanager.ui.export_dialog import ExportDialog, quantity
from rbmanager.ui.export_job import ExportJob
from rbmanager.ui.genres import genre_name
from rbmanager.ui.song_warning import confirm_song, flag_song


def asset_sizes(result):
    root = PurePosixPath(result.dta_path).parent.parts
    totals = Counter()
    for item in result.items:
        if item.is_file:
            parts = PurePosixPath(item.name).parts
            if parts[: len(root)] == root and len(parts) >= len(root) + 2:
                totals[parts[len(root)]] += item.data_size
    return {s.identifier: totals[s.asset_path.split("/")[1]] for s in result.songs}


def size_label(size):
    if size >= 1024**3:
        return f"{size / 1024**3:.2f} GiB"
    if size >= 1024**2:
        return f"{size / 1024**2:.1f} MiB"
    return f"{size:,} B"


class Inspection(QThread):
    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.path = self.path.resolve(strict=True)
            service = SourceIdentityService()
            self.identity = service.capture_path(self.path)
            self.result = inspect_file(self.path)
            service.verify_path(self.path, self.identity)
        except Exception as exc:
            self.result = None
            self.error = str(exc) or type(exc).__name__


def label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    return widget


class MainWindow(QMainWindow):
    def __init__(self, *, selection_path=None):
        super().__init__()
        if selection_path is None:
            root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
            selection_path = Path(root) / "selections.sqlite3"
        self.store = SelectionStore(selection_path)
        self.info = self.key = None
        self.setWindowTitle("Rock Band DLC Manager")
        self.resize(1020, 680)
        self.job = None
        self.closing = False
        self.export_job = None
        self.source = self.identity = None
        self.settings = QSettings("RBManager", "Rock Band DLC Manager")
        self.guard = self.settings.value("fat32", True, type=bool)
        self.mode = ExecutionMode(self.settings.value("mode", "auto"))
        self.risks = {}
        self.songs = ()
        self.sizes = {}
        panel = QWidget()
        self.setCentralWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(26, 24, 26, 20)
        layout.setSpacing(14)
        header = QHBoxLayout()
        self.heading = label("Rock Band DLC Manager")
        self.heading.setObjectName("heading")
        header.addWidget(self.heading, 1)
        self.open_button = QPushButton("Open package…")
        self.open_button.setObjectName("open")
        self.open_button.setShortcut(QKeySequence.StandardKey.Open)
        self.open_button.clicked.connect(self.choose)
        self.preferences = QPushButton(f"Settings · {self.mode.value.title()}")
        self.preferences.clicked.connect(self.configure)
        self.restore = QPushButton("Use selection from package…")
        self.restore.clicked.connect(self.choose_selection)
        self.catalog_button = QPushButton("Catalog…")
        self.catalog_button.clicked.connect(self.open_catalog)
        header.addWidget(self.catalog_button)
        header.addWidget(self.restore)
        header.addWidget(self.preferences)
        header.addWidget(self.open_button)
        layout.addLayout(header)
        self.details = label("Open a PS3 .pkg file to inspect its contents and choose songs.")
        layout.addWidget(self.details)
        self.notice = label()
        self.notice.setObjectName("notice")
        self.notice.hide()
        layout.addWidget(self.notice)
        self.preference_note = label()
        self.preference_note.hide()
        layout.addWidget(self.preference_note)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search title, artist, album, genre, year or ID")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        tools.addWidget(self.search, 1)
        self.artist = QComboBox()
        self.genre = QComboBox()
        for box, title in ((self.artist, "All artists"), (self.genre, "All genres")):
            box.addItem(title)
            box.setAccessibleName(title)
            box.setMinimumContentsLength(14)
            box.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            box.currentIndexChanged.connect(self.refresh)
            tools.addWidget(box)
        self.reset = QPushButton("Reset filters")
        self.reset.clicked.connect(self.reset_filters)
        tools.addWidget(self.reset)
        layout.addLayout(tools)
        actions = QHBoxLayout()
        self.master = QCheckBox("Select visible")
        self.master.clicked.connect(self.mark)
        actions.addWidget(self.master)
        self.invert = QPushButton("Invert visible")
        self.invert.clicked.connect(lambda: self.mark(None))
        actions.addWidget(self.invert)
        self.scope = QComboBox()
        self.scope.addItems(["All songs", "Selected only", "Excluded only"])
        self.scope.currentIndexChanged.connect(self.refresh)
        actions.addWidget(self.scope)
        self.counts = label()
        self.counts.setWordWrap(False)
        actions.addWidget(self.counts)
        actions.addStretch()
        self.ids = QCheckBox("Show IDs")
        actions.addWidget(self.ids)
        layout.addLayout(actions)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Song", "Artist", "Album", "Genre", "Year", "ID"])
        self.table.setColumnHidden(5, True)
        self.ids.toggled.connect(lambda visible: self.table.setColumnHidden(5, not visible))
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(58)
        for col, width in enumerate((170, 175, 128, 72, 128), 1):
            self.table.setColumnWidth(col, width)
        self.table.itemChanged.connect(self.selection_changed)
        self.table.model().layoutChanged.connect(lambda: self.filter_rows(self.search.text()))
        layout.addWidget(self.table, 1)
        self.capacity = label()
        layout.addWidget(self.capacity)
        self.summary = label()
        self.statusBar().addWidget(self.summary, 1)
        self.statusBar().setContentsMargins(20, 5, 20, 10)
        self.export_button = QPushButton("Export package…")
        self.export_button.setObjectName("open")
        self.export_button.clicked.connect(self.save)
        self.statusBar().addPermanentWidget(self.export_button)
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #121820; color: #edf2f7; font-size: 14px; }
            QLabel#heading { font-size: 22px; font-weight: bold; }
            QLabel#notice { color: #ffd288; }
            QLineEdit, QComboBox, QPushButton { background: #213143; border: 1px solid #43556a;
                border-radius: 6px; padding: 9px; }
            QPushButton:hover, QLineEdit:focus { border-color: #55dcc0; }
            QPushButton#open { background: #65e4c4; color: #10241f; font-weight: bold; }
            QPushButton:disabled, QLineEdit:disabled { color: #8495aa; }
            QTableWidget { background: #161f2a; alternate-background-color: #1b2734;
                selection-background-color: #29566a; selection-color: white; border: none; }
            QScrollBar:vertical { background: #121820; width: 12px; }
            QScrollBar::handle:vertical { background: #52677c; border-radius: 4px;
                min-height: 28px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
            QHeaderView::section { background: #243444; color: #cfe3ef; padding: 8px;
                border: none; font-weight: bold; }
        """)
        self.update_counts()

    def open_catalog(self):
        dialog = CatalogDialog(self)
        dialog.changed.connect(self.sync_selection)
        dialog.exec()
        if dialog.target is not None:
            self.load(dialog.target)
        dialog.deleteLater()

    def sync_selection(self, key, ids):
        if key != self.key:
            return
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            checked = self.table.item(row, 5).text() in ids
            state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            self.table.item(row, 0).setCheckState(state)
        self.table.blockSignals(False)
        self.refresh()
        self.preference_note.setText("Selection updated from catalog.")
        self.preference_note.show()

    def configure(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Export settings")
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Processing mode"))
        modes = QComboBox()
        modes.addItems([m.value.title() for m in ExecutionMode])
        modes.setCurrentText(self.mode.value.title())
        layout.addWidget(modes)
        guard = QCheckBox("Limit output to FAT32 file size (4,294,967,295 bytes)")
        guard.setChecked(self.guard)
        layout.addWidget(guard)
        layout.addWidget(label("Export to a local drive first, then copy the package to USB."))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            self.mode = ExecutionMode(modes.currentText().lower())
            self.guard = guard.isChecked()
            self.settings.setValue("fat32", self.guard)
            self.settings.setValue("mode", self.mode.value)
            self.preferences.setText(f"Settings · {self.mode.value.title()}")
            self.update_counts()
        dialog.deleteLater()

    def _folder(self, key: str, fallback: Path) -> Path:
        saved = self.settings.value(key, "", type=str)
        if saved:
            folder = Path(saved)
            if folder.is_absolute() and folder.is_dir():
                return folder
        return fallback if fallback.is_dir() else Path.home()

    def save(self):
        if self.export_job is not None:
            self.export_job.cancel.set()
            self.export_dialog.cancelling()
            self.export_button.setEnabled(False)
            self.summary.setText("Cancelling after the current operation…")
            return
        folder = self._folder("folders/export", self.source.parent)
        suggested = folder / (self.source.stem + "-curated.pkg")
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Export to a new package",
            str(suggested),
            "PS3 packages (*.pkg)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if name:
            self.settings.setValue("folders/export", str(Path(name).parent))
            self.start_export(Path(name if name.lower().endswith(".pkg") else name + ".pkg"))

    def start_export(self, target):
        if self.job or self.export_job or not self.selected_ids():
            return
        self.export_job = ExportJob(
            self,
            self.source,
            self.identity,
            self.selected_ids(),
            target,
            self.mode,
            limit=FAT32_MAX if self.guard else None,
        )
        self.export_dialog = ExportDialog(self, target, len(self.selected_ids()))
        self.export_dialog.cancel_requested.connect(self.save)
        self.export_dialog.finished.connect(self.export_dialog.deleteLater)
        self.export_dialog.show()
        self.centralWidget().setEnabled(False)
        self.export_button.setText("Cancel export")
        self.export_job.progress.connect(self.show_progress)
        self.export_job.finished.connect(self.export_finished)
        self.export_job.start()

    @Slot(str)
    def show_progress(self, text):
        if self.export_job and not self.export_job.cancel.is_set():
            self.export_dialog.stage.setText(text)
            self.summary.setText(text)

    @Slot()
    def export_finished(self):
        job = self.export_job
        self.export_job = None
        job.deleteLater()
        self.centralWidget().setEnabled(True)
        self.export_button.setText("Export package…")
        self.export_dialog.finish(job.outcome, job.message)
        self.notice.setText(job.message)
        self.notice.show()
        self.update_counts()
        if self.closing:
            self.export_dialog.close()
            self.close()

    def choose(self):
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Open package",
            str(self._folder("folders/source", Path.home())),
            "PS3 packages (*.pkg *.PKG)",
        )
        if name:
            self.load(Path(name))

    def choose_selection(self):
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Replace selection from a curated copy",
            str(self._folder("folders/export", self.source.parent)),
            "PS3 packages (*.pkg *.PKG)",
        )
        if name:
            self.load(Path(name), selection_only=True)

    def load(self, path, *, selection_only=False):
        if self.job is not None or self.export_job is not None:
            return
        self.centralWidget().setEnabled(False)
        self.previous_details = self.details.text()
        self.selection_only = selection_only
        self.open_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.notice.hide()
        self.details.setText(f"Inspecting {path.name}…")
        self.job = Inspection(path, self)
        self.job.finished.connect(self.finished)
        self.job.start()

    @Slot()
    def finished(self):
        job = self.job
        self.job = None
        job.deleteLater()
        if self.closing:
            self.close()
            return
        self.open_button.setEnabled(True)
        self.centralWidget().setEnabled(True)
        result = job.result
        if self.selection_only:
            self.details.setText(self.previous_details)
            try:
                if result is None:
                    raise ValueError(job.error)
                ids = imported_ids(self.info, result)
            except ValueError as exc:
                self.preference_note.setText(f"Selection unchanged. {exc}")
                self.preference_note.show()
                self.update_counts()
                return
            self.reset_filters()
            self.table.blockSignals(True)
            for row in range(self.table.rowCount()):
                identifier = self.table.item(row, 5).text()
                included = identifier in ids and identifier not in self.risks
                state = Qt.CheckState.Checked if included else Qt.CheckState.Unchecked
                self.table.item(row, 0).setCheckState(state)
            self.table.blockSignals(False)
            self.selection_changed()
            return
        self.preference_note.hide()
        self.key = self.info = None
        self.reset_filters()
        for box in (self.artist, self.genre):
            while box.count() > 1:
                box.removeItem(box.count() - 1)
        self.table.setSortingEnabled(False)
        self.table.clearContents()
        self.table.setRowCount(0)
        self.heading.setText(job.path.name)
        self.risks = {}
        self.songs = ()
        self.sizes = {}
        message = job.error
        if result is not None:
            issues = result.validation.errors + result.validation.warnings
            message = "\n".join(
                f"{i.message} ({i.path})" if i.path else i.message for i in issues[:5]
            )
            if len(issues) > 5:
                message += f"\n{len(issues) - 5} more issues"
        self.notice.setText(message)
        self.notice.setVisible(bool(message))
        if result is None or not result.is_valid:
            self.details.setText("Unable to open this package.")
            self.update_counts()
            return
        self.source, self.identity = job.path, job.identity
        self.settings.setValue("folders/source", str(job.path.absolute().parent))
        self.songs = result.songs
        self.risks = result.song_warnings
        self.info = result
        self.key = selection_key(result)
        try:
            saved = self.store.load(self.key, {s.identifier for s in self.songs})
        except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
            saved = None
            self.preference_note.setText("Could not read saved selection. Using defaults.")
            self.preference_note.show()
        if saved is not None:
            self.preference_note.setText(f"Restored {len(saved)} of {len(self.songs)} songs.")
            self.preference_note.show()
        self.sizes = asset_sizes(result)
        self.artist.addItems(sorted({s.artist or "Unknown" for s in self.songs}, key=str.casefold))
        self.genre.addItems(sorted({genre_name(s.genre) for s in self.songs}, key=str.casefold))
        self.details.setText(
            f"{result.sfo.title}   ·   {result.sfo.title_id}   ·   "
            f"{quantity(len(self.songs), 'song')}"
            f"   ·   {quantity(result.item_count, 'item')}   ·   "
            f"{quantity(result.validation.warning_count, 'warning')}"
        )
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.songs))
        for row, song in enumerate(self.songs):
            fields = (
                song.title,
                song.artist or "Unknown",
                song.album,
                genre_name(song.genre),
                song.year,
                song.identifier,
            )
            for column, value in enumerate(fields):
                item = QTableWidgetItem(str(value or ""))
                item.setToolTip(item.text())
                if column == 3:
                    item.setData(Qt.ItemDataRole.UserRole, song.genre or "")
                if column == 0:
                    warning = self.risks.get(song.identifier)
                    if warning:
                        flag_song(item, warning)
                    included = not warning if saved is None else song.identifier in saved
                    item.setCheckState(
                        Qt.CheckState.Checked if included else Qt.CheckState.Unchecked
                    )
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self.table.setSortingEnabled(True)
        self.table.sortItems(0, Qt.SortOrder.AscendingOrder)
        self.update_counts()

    def selected_ids(self):
        ids = {
            self.table.item(row, 5).text()
            for row in range(self.table.rowCount())
            if self.table.item(row, 0).checkState() == Qt.CheckState.Checked
        }
        return tuple(s.identifier for s in self.songs if s.identifier in ids)

    def reset_filters(self):
        self.search.clear()
        self.artist.setCurrentIndex(0)
        self.genre.setCurrentIndex(0)
        self.scope.setCurrentIndex(0)

    def refresh(self):
        self.filter_rows(self.search.text())

    def filter_rows(self, text):
        query = text.strip().casefold()
        for row in range(self.table.rowCount()):
            cells = [self.table.item(row, c) for c in range(6)]
            raw = cells[3].data(Qt.ItemDataRole.UserRole) or ""
            match = query in raw.casefold() or any(
                query in cell.text().casefold() for cell in cells
            )
            for box, column in ((self.artist, 1), (self.genre, 3)):
                if box.currentIndex() > 0 and cells[column].text() != box.currentText():
                    match = False
            checked = cells[0].checkState() == Qt.CheckState.Checked
            if self.scope.currentIndex() and checked != (self.scope.currentIndex() == 1):
                match = False
            self.table.setRowHidden(row, not match)
        self.update_counts()

    def mark(self, checked):
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            if not self.table.isRowHidden(row):
                if self.table.item(row, 5).text() in self.risks:
                    continue
                on = checked
                if on is None:
                    on = self.table.item(row, 0).checkState() != Qt.CheckState.Checked
                state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
                self.table.item(row, 0).setCheckState(state)
        self.table.blockSignals(False)
        self.selection_changed()

    def selection_changed(self, item=None):
        if item is not None and item.column() == 0 and item.checkState() == Qt.CheckState.Checked:
            identifier = self.table.item(item.row(), 5).text()
            if warning := self.risks.get(identifier):
                if not confirm_song(self, item.text(), warning):
                    with QSignalBlocker(self.table):
                        item.setCheckState(Qt.CheckState.Unchecked)
                    return
        self.refresh()
        if self.key is None:
            return
        try:
            self.store.save(self.key, self.selected_ids())
        except (OSError, sqlite3.Error):
            self.preference_note.setText("Selection is in memory only. Could not save locally.")
        else:
            self.preference_note.setText("Selection saved locally.")
        self.preference_note.show()

    def update_counts(self):
        selected = set(self.selected_ids())
        visible = {
            self.table.item(i, 5).text()
            for i in range(self.table.rowCount())
            if not self.table.isRowHidden(i)
        }
        for control in (self.search, self.artist, self.genre, self.ids, self.scope):
            control.setEnabled(bool(self.songs))
        self.reset.setEnabled(
            bool(
                self.search.text()
                or self.artist.currentIndex()
                or self.genre.currentIndex()
                or self.scope.currentIndex()
            )
        )
        self.restore.setEnabled(bool(self.songs))
        eligible = visible.difference(self.risks)
        self.invert.setEnabled(bool(eligible))
        hint = "Unverified songs must be changed individually." if self.risks else ""
        self.master.setToolTip(hint)
        self.invert.setToolTip(hint)
        self.export_button.setEnabled(bool(selected) and self.job is None)
        self.master.setEnabled(bool(eligible))
        state = Qt.CheckState.Unchecked
        if eligible and eligible <= selected:
            state = Qt.CheckState.Checked
        elif eligible & selected:
            state = Qt.CheckState.PartiallyChecked
        self.master.setCheckState(state)
        self.master.setTristate(state == Qt.CheckState.PartiallyChecked)
        self.counts.setText(
            f"{len(visible)} visible · {len(selected)} of {len(self.songs)} selected"
        )
        kept = sum(self.sizes[key] for key in selected)
        self.capacity.setVisible(bool(self.guard and selected))
        if self.songs:
            excluded = sum(self.sizes.values()) - kept
            size = self.identity.size
            remaining = FAT32_MAX - (size - excluded)
            near = remaining <= FAT32_MAX // 10
            prefix = "Near limit · " if near else ""
            self.capacity.setText(
                f"{prefix}FAT32 · Estimated room left {size_label(remaining)}"
                if remaining >= 0
                else f"Estimated {size_label(-remaining)} over FAT32 limit · Checked on export"
            )
            self.capacity.setStyleSheet("color: #ffd288" if near else "color: #aac1d3")
            estimate = size_label(size - excluded) if selected else "—"
            self.summary.setText(
                f"Original {size_label(size)}   ·   Est. output {estimate}   ·   "
                f"Excluded {size_label(excluded)} ({excluded / size:.1%})"
            )
        else:
            self.summary.setText("No package loaded")

    def closeEvent(self, event):
        if self.export_job:
            self.closing = True
            self.save()
            event.ignore()
            return
        if self.job is not None:
            self.closing = True
            self.details.setText("Waiting for inspection to finish…")
            event.ignore()
        else:
            event.accept()
