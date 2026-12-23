"""Persistent feedback for a background package export."""

from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout


def quantity(count, noun):
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


class ExportDialog(QDialog):
    cancel_requested = Signal()

    def __init__(self, parent, target, count):
        super().__init__(parent)
        self.setModal(True)
        self.setWindowTitle("Package export")
        self.setMinimumWidth(480)
        self.target = target
        self.running = True
        self.started = monotonic()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(14)

        def text(value):
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setText(value)
            layout.addWidget(label)
            return label

        self.title = text("Exporting package")
        self.title.setObjectName("heading")
        name = text(target.name)
        name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setAccessibleName("Export in progress")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(9)
        self.bar.setStyleSheet("""
            QProgressBar { background: #314156; border: none; border-radius: 4px; }
            QProgressBar::chunk { background: #65e4c4; border-radius: 4px; }
        """)
        layout.addWidget(self.bar)
        self.stage = text("Starting export…")
        self.stage.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.stage.setMaximumWidth(510)
        self.meta = text("")
        self.meta.setStyleSheet("color: #b2c5d6")
        self.count = count
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        self.tick()
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.folder = QPushButton("Open folder")
        self.folder.clicked.connect(self.open_folder)
        self.folder.hide()
        buttons.addWidget(self.folder)
        self.action = QPushButton("Cancel export")
        self.action.setAutoDefault(False)
        self.action.clicked.connect(self.reject)
        buttons.addWidget(self.action)
        layout.addLayout(buttons)

    def tick(self):
        minutes, seconds = divmod(int(monotonic() - self.started), 60)
        self.meta.setText(f"{quantity(self.count, 'song')}   ·   Elapsed {minutes:02}:{seconds:02}")

    def open_folder(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.target.parent))):
            self.stage.setText(f"Could not open the folder. Saved to {self.target}")

    def cancelling(self):
        self.action.setEnabled(False)
        self.title.setText("Cancellation requested")
        self.stage.setText("Waiting for the current operation to finish…")

    def reject(self):
        if self.running:
            if self.action.isEnabled():
                self.cancel_requested.emit()
            return
        super().reject()

    def finish(self, outcome, message):
        self.running = False
        self.timer.stop()
        self.tick()
        self.bar.hide()
        self.title.setText(outcome)
        self.stage.setText(message)
        self.folder.setVisible(outcome == "Export complete")
        self.action.setEnabled(True)
        self.action.setText("Done")
        self.action.setDefault(True)
        self.action.setFocus()
        self.adjustSize()
