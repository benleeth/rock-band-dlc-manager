from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMessageBox


def flag_song(item, warning):
    item.setToolTip(f"{item.text()} — {warning}")
    item.setForeground(QColor("#ffd288"))
    item.setText(f"⚠ {item.text()}")


def confirm_song(parent, title, warning):
    dialog = QMessageBox(parent)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setWindowTitle("Unverified audio")
    dialog.setText(f"Include {title} despite the audio warning?")
    dialog.setInformativeText(warning)
    dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    dialog.setDefaultButton(QMessageBox.StandardButton.No)
    return dialog.exec() == QMessageBox.StandardButton.Yes
