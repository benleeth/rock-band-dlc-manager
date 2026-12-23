from collections import defaultdict
from concurrent.futures import CancelledError
from pathlib import Path
from threading import Event

from PySide6.QtCore import QSignalBlocker, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from rbmanager.services.catalog import Catalog, scan
from rbmanager.ui.compare_dialog import CompareDialog
from rbmanager.ui.export_dialog import quantity
from rbmanager.ui.scan_report import ScanReport
from rbmanager.ui.song_warning import confirm_song, flag_song


class ScanJob(QThread):
    progress = Signal(str)

    def __init__(self, parent, root):
        super().__init__(parent)
        self.root = root
        self.cancel = Event()
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = scan(self.root, self.cancel, self.progress.emit)
        except CancelledError:
            self.error = "Scan cancelled."
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class CatalogDialog(QDialog):
    changed = Signal(str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.store = parent.store
        self.job = None
        self.target = None
        self.closing = False
        self.setWindowTitle("Song catalog")
        self.resize(1040, 670)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        top = QHBoxLayout()
        heading = QLabel("Song catalog")
        heading.setObjectName("heading")
        top.addWidget(heading, 1)
        self.rescan = QPushButton("Rescan")
        self.rescan.clicked.connect(self.rescan_clicked)
        top.addWidget(self.rescan)
        self.folder = QPushButton("Scan folder…")
        self.folder.setObjectName("open")
        self.folder.clicked.connect(self.choose)
        top.addWidget(self.folder)
        layout.addLayout(top)
        self.path = QLabel()
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        self.path.setWordWrap(True)
        layout.addWidget(self.path)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search songs, artists, albums, genres, IDs or packages")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        self.package = QComboBox()
        self.package.setMaximumWidth(290)
        filters.addWidget(self.package)
        self.scope = QComboBox()
        self.scope.addItems(["All songs", "Repeated IDs", "Selected only", "Excluded only"])
        filters.addWidget(self.scope)
        layout.addLayout(filters)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Song", "Artist", "Package", "Song ID", "ID status"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, width in enumerate([180, 240, 160, 105], 1):
            self.table.setColumnWidth(i, width)
        layout.addWidget(self.table, 1)
        self.report = ScanReport()
        layout.addWidget(self.report)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(86)
        layout.addWidget(self.notes)
        bottom = QHBoxLayout()
        self.summary = QLabel()
        bottom.addWidget(self.summary, 1)
        self.open_button = QPushButton("Open selected package")
        self.open_button.clicked.connect(self.open_row)
        self.compare = QPushButton("Compare versions…")
        self.compare.clicked.connect(self.compare_versions)
        bottom.addWidget(self.compare)
        bottom.addWidget(self.open_button)
        done = QPushButton("Close")
        done.clicked.connect(self.reject)
        bottom.addWidget(done)
        layout.addLayout(bottom)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.table.itemChanged.connect(self.toggle)
        self.table.cellDoubleClicked.connect(self.open_row)
        self.table.itemSelectionChanged.connect(self.update_button)
        self.table.currentCellChanged.connect(self.update_button)
        self.search.textChanged.connect(self.refresh)
        self.package.currentIndexChanged.connect(self.refresh)
        self.scope.currentIndexChanged.connect(self.refresh)
        self.table.model().layoutChanged.connect(self.refresh)
        self.catalog = Catalog("", [], [])
        self.duplicates = set()
        try:
            self.display(Catalog.load(self.store))
        except Exception as exc:
            self.display(Catalog("", [], [str(exc)]))

    def display(self, catalog):
        from rbmanager.ui.genres import genre_name

        risks = defaultdict(set)
        ids = defaultdict(set)
        for row in catalog.entries:
            ids[row.key].add(row.identifier)
            if row.warning:
                risks[row.key].add(row.identifier)
        picks = {}
        for key, available in ids.items():
            saved = self.store.load(key, available)
            picks[key] = available - risks[key] if saved is None else saved
        self.picks = picks
        self.catalog = catalog
        self.duplicates = catalog.duplicates()
        self.path.setText(catalog.root or "Scan a folder to index its packages and subfolders.")
        self.report.display(catalog)
        self.notes.setPlainText("\n".join(catalog.notes) if not catalog.root else "")
        self.notes.setVisible(bool(self.notes.toPlainText()))
        self.package.blockSignals(True)
        self.package.clear()
        self.package.addItem("All packages")
        for path in sorted({r.path for r in catalog.entries}):
            self.package.addItem(str(Path(path).relative_to(catalog.root)), path)
        self.package.blockSignals(False)
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.table.setRowCount(len(catalog.entries))
        self.searchable = {}
        for i, row in enumerate(catalog.entries):
            repeated = row.identifier in self.duplicates
            fields = (
                row.title,
                row.artist,
                Path(row.path).name,
                row.identifier,
                "Repeated" if repeated else "",
            )
            self.searchable[row] = " ".join(
                (*fields, row.album, row.genre, genre_name(row.genre), row.year)
            ).casefold()
            for col, value in enumerate(fields):
                item = QTableWidgetItem(value)
                item.setToolTip(row.path if col == 2 else value)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, row)
                    if row.warning:
                        flag_song(item, row.warning)
                    checked = row.identifier in picks[row.key]
                    item.setCheckState(
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                    )
                self.table.setItem(i, col, item)
        self.table.blockSignals(False)
        self.table.setSortingEnabled(True)
        self.table.sortItems(0, Qt.SortOrder.AscendingOrder)
        self.rescan.setEnabled(bool(catalog.root))
        self.refresh()

    def refresh(self):
        query = self.search.text().casefold().strip()
        path = self.package.currentData()
        scope = self.scope.currentIndex()
        visible = 0
        for i in range(self.table.rowCount()):
            item = self.table.item(i, 0)
            if item is None:
                continue
            row = item.data(Qt.ItemDataRole.UserRole)
            checked = row.identifier in self.picks[row.key]
            show = (not path or path == row.path) and query in self.searchable[row]
            show &= (True, row.identifier in self.duplicates, checked, not checked)[scope]
            self.table.setRowHidden(i, not show)
            visible += show
        self.summary.setText(
            f"{quantity(len(self.picks), 'package')}   ·   "
            f"{visible:,} of {len(self.catalog.entries):,} visible"
            f"   ·   {sum(map(len, self.picks.values())):,} selected"
            f"   ·   {quantity(len(self.duplicates), 'repeated ID')}"
        )
        self.update_button()

    def toggle(self, item):
        if item.column() != 0:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        updated = self.picks[row.key].copy()
        if item.checkState() == Qt.CheckState.Checked:
            if row.warning and not confirm_song(self, row.title, row.warning):
                with QSignalBlocker(self.table):
                    item.setCheckState(Qt.CheckState.Unchecked)
                return
            updated.add(row.identifier)
        else:
            updated.discard(row.identifier)
        try:
            self.store.save(row.key, sorted(updated))
        except Exception as exc:
            self.table.blockSignals(True)
            checked = row.identifier in self.picks[row.key]
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.table.blockSignals(False)
            self.notes.appendPlainText(f"Selection unchanged. {exc}")
            self.notes.show()
            return
        self.picks[row.key] = updated
        self.changed.emit(row.key, updated)
        self.refresh()

    def update_button(self):
        i = self.table.currentRow()
        self.open_button.setEnabled(self.job is None and i >= 0 and not self.table.isRowHidden(i))

        item = self.table.item(i, 0)
        self.compare.setEnabled(
            bool(
                self.open_button.isEnabled()
                and item
                and item.data(Qt.ItemDataRole.UserRole).identifier in self.duplicates
            )
        )

    def compare_versions(self):
        if not self.compare.isEnabled():
            return
        identifier = (
            self.table.item(self.table.currentRow(), 0).data(Qt.ItemDataRole.UserRole).identifier
        )
        rows = [row for row in self.catalog.entries if row.identifier == identifier]
        dialog = CompareDialog(self, rows, self.picks, self.catalog.root)
        try:
            if not dialog.exec():
                return
            for row in rows:
                if (
                    row.warning
                    and identifier not in self.picks[row.key]
                    and dialog.choices[row.key].isChecked()
                    and not confirm_song(self, row.title, row.warning)
                ):
                    return
            changes = {}
            for key, choice in dialog.choices.items():
                if choice.isChecked() != (identifier in self.picks[key]):
                    changes[key] = self.picks[key] ^ {identifier}
            if not changes:
                return
            try:
                self.store.save_many({key: sorted(ids) for key, ids in changes.items()})
            except Exception as exc:
                self.notes.appendPlainText(f"Selections unchanged. {exc}")
                self.notes.show()
                return
            self.picks.update(changes)
            self.table.blockSignals(True)
            try:
                for i in range(self.table.rowCount()):
                    item = self.table.item(i, 0)
                    row = item.data(Qt.ItemDataRole.UserRole)
                    if row.identifier == identifier and row.key in changes:
                        keep = identifier in changes[row.key]
                        item.setCheckState(
                            Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked
                        )
            finally:
                self.table.blockSignals(False)
            for key, ids in changes.items():
                self.changed.emit(key, ids)
            self.refresh()
        finally:
            dialog.deleteLater()

    def open_row(self):
        if self.open_button.isEnabled():
            row = self.table.item(self.table.currentRow(), 0).data(Qt.ItemDataRole.UserRole)
            self.target = Path(row.path)
            self.accept()

    def choose(self):
        if self.job:
            self.job.cancel.set()
            self.folder.setEnabled(False)
            return
        name = QFileDialog.getExistingDirectory(self, "Choose a package folder")
        if name:
            self.start(Path(name))

    def rescan_clicked(self):
        self.start(Path(self.catalog.root))

    def start(self, root):
        if self.job:
            return
        self.report.setEnabled(False)
        self.job = ScanJob(self, root)
        self.folder.setText("Cancel scan")
        self.rescan.setEnabled(False)
        self.table.setEnabled(False)
        self.update_button()
        self.path.setText("Finding packages…")
        self.job.progress.connect(self.path.setText)
        self.job.finished.connect(self.completed)
        self.job.start()

    @Slot()
    def completed(self):
        job = self.job
        self.job = None
        job.deleteLater()
        self.report.setEnabled(True)
        self.folder.setText("Scan folder…")
        self.folder.setEnabled(True)
        self.table.setEnabled(True)
        self.rescan.setEnabled(bool(self.catalog.root))
        self.update_button()
        if self.closing:
            self.reject()
            return
        self.path.setText(self.catalog.root)
        if job.cancel.is_set() or job.error:
            self.path.setText(job.error or "Scan cancelled.")
            return
        if not job.result.entries:
            self.report.display(job.result)
            self.path.setText(f"No packages indexed from {job.result.root}. Catalog unchanged.")
            self.report.toggle.setChecked(True)
            return
        try:
            job.result.save(self.store)
            self.search.clear()
            self.scope.setCurrentIndex(0)
            self.display(job.result)
        except Exception as exc:
            self.path.setText(f"Catalog error. {exc}")

    def reject(self):
        if self.job:
            self.closing = True
            self.job.cancel.set()
        else:
            super().reject()
