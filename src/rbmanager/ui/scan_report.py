"""Collapsible compatibility report for the latest scan."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

STATUSES = {
    "accepted": "Accepted",
    "warned": "With warnings",
    "rejected": "Rejected",
    "skipped": "Skipped copies",
    "failed": "Scan errors",
}


class ScanReport(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.toggle = QPushButton("Scan report")
        self.toggle.setCheckable(True)
        bar.addWidget(self.toggle)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        bar.addWidget(self.summary, 1)
        self.save = QPushButton("Export JSON…")
        self.save.clicked.connect(self.export)
        bar.addWidget(self.save)
        layout.addLayout(bar)
        self.panel = QWidget()
        body = QVBoxLayout(self.panel)
        body.setContentsMargins(0, 0, 0, 0)
        filters = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItem("Needs review", "issues")
        self.filter.addItem("All packages", "all")
        for status, label in STATUSES.items():
            self.filter.addItem(label, status)
        filters.addWidget(self.filter)
        self.location = QLabel()
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setWordWrap(True)
        filters.addWidget(self.location, 1)
        body.addLayout(filters)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(170)
        body.addWidget(self.details)
        layout.addWidget(self.panel)
        self.panel.hide()
        self.toggle.toggled.connect(self.panel.setVisible)
        self.toggle.toggled.connect(self.refresh)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.catalog = None

    def display(self, catalog):
        self.catalog = catalog
        self.toggle.setChecked(False)
        self.location.setText(catalog.root)
        self.setVisible(bool(catalog.root))
        self.toggle.setEnabled(bool(catalog.packages))
        self.save.setEnabled(bool(catalog.packages))
        if not catalog.packages:
            self.summary.setText("Rescan to collect detailed results for this catalog.")
            return
        counts = catalog.report()["counts"]
        self.summary.setText(
            "   ·   ".join(
                f"{counts[k]} {label.lower()}"
                for k, label in STATUSES.items()
                if counts[k] or k in ("accepted", "warned", "rejected")
            )
        )
        self.filter.setCurrentIndex(0 if len(catalog.packages) != counts["accepted"] else 1)
        self.refresh()

    def refresh(self):
        expanded = self.toggle.isChecked()
        self.toggle.setText("Hide report" if expanded else "Scan report")
        if not expanded or not self.catalog:
            return
        scope = self.filter.currentData()
        lines = []
        for package in self.catalog.packages:
            status = package["status"]
            if scope not in ("all", status) and not (scope == "issues" and status != "accepted"):
                continue
            lines.append(f"{STATUSES[status]}   ·   {package['package']}")
            if "matches" in package:
                lines.append(f"    Same selection metadata as {package['matches']}")
            for issue in package["issues"]:
                lines.append(f"    {issue['severity']}   {issue['code']}   {issue['message']}")
                if issue["path"]:
                    lines.append(f"    {issue['path']}")
            lines.append("")
        self.details.setPlainText("\n".join(lines) or "No matching packages.")

    def export(self):
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Save compatibility report",
            "catalog-compatibility.json",
            "JSON (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            return
        path = Path(name if name.lower().endswith(".json") else name + ".json")
        self.toggle.setChecked(True)
        try:
            self.catalog.export_report(path)
        except FileExistsError:
            self.location.setText("File already exists. Choose a new filename.")
        except (OSError, ValueError) as exc:
            self.location.setText(f"Export failed. {exc}")
        else:
            self.location.setText(f"Report saved to {path}")
