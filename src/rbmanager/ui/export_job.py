from concurrent.futures import CancelledError
from threading import Event

from PySide6.QtCore import QThread, Signal

from rbmanager.services.package_export import export_selection
from rbmanager.services.source_identity import SourceIdentityError


class ExportJob(QThread):
    progress = Signal(str)

    def __init__(self, parent, source, identity, identifiers, destination, mode, *, limit=None):
        super().__init__(parent)
        self.limit = limit
        self.cancel = Event()
        self.args = source, identity, identifiers, destination, mode
        self.message = ""
        self.outcome = "Export failed"

    def run(self):
        destination = self.args[3]
        try:
            export_selection(*self.args, self.cancel, self.progress.emit, limit=self.limit)
            self.outcome = "Export complete"
            self.message = f"Exported to {destination}"
        except CancelledError:
            self.outcome = "Export cancelled"
            self.message = "Export cancelled."
        except SourceIdentityError:
            self.message = "File changed or unavailable. Reopen the source package and try again."
        except Exception as exc:
            self.message = f"Export error: {exc or type(exc).__name__}"
