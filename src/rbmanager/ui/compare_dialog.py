"""Review every indexed occurrence of one identifier, including filtered rows."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from rbmanager.ui.genres import genre_name


class CompareDialog(QDialog):
    def __init__(self, parent, rows, picks, root):
        super().__init__(parent)
        self.setWindowTitle("Compare repeated ID")
        self.resize(min(1080, 180 + 320 * len(rows)), 440)
        layout = QVBoxLayout(self)
        title = QLabel()
        title.setObjectName("heading")
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setText(rows[0].identifier)
        layout.addWidget(title)
        hint = QLabel(
            "Check each version to keep. A shared ID can refer to different recordings. "
            "This includes packages hidden by filters."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        fields = ["Package", "Song", "Artist", "Album", "Year", "Genre", "Selection"]
        table = QTableWidget(len(fields), len(rows))
        table.horizontalHeader().hide()
        table.setVerticalHeaderLabels(fields)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        self.choices = {}
        for col, row in enumerate(rows):
            table.setColumnWidth(col, 312)
            values = [
                str(Path(row.path).relative_to(root)),
                row.title,
                row.artist,
                row.album,
                row.year,
                genre_name(row.genre),
            ]
            for i, value in enumerate(values):
                item = QTableWidgetItem(value or "—")
                item.setToolTip(value)
                table.setItem(i, col, item)
            choice = QCheckBox("⚠ Keep unverified audio" if row.warning else "Keep in this package")
            choice.setToolTip(row.warning)
            choice.setChecked(row.identifier in picks[row.key])
            self.choices[row.key] = choice
            table.setCellWidget(len(fields) - 1, col, choice)
        table.verticalHeader().setMinimumSectionSize(38)
        table.verticalHeader().setFixedWidth(102)
        table.resizeRowsToContents()
        layout.addWidget(table)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
