"""Stage a package privately and publish it without replacing an existing file."""

import hashlib
import os
from collections.abc import Callable
from concurrent.futures import CancelledError
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from rbmanager.models.extraction_result import ExtractionResult
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.services.workspace_manager import WorkspaceManager


class RepackOutputError(RuntimeError):
    pass


class RepackOutput:
    def __init__(self, manager: WorkspaceManager):
        self.manager = manager
        self.identity = SourceIdentityService()

    def _check(self, extraction: ExtractionResult, cancel: Event | None) -> None:
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        ws = extraction.workspace
        if not self.manager.owns(ws) or ws.root.resolve(strict=True) != ws.root:
            raise RepackOutputError("Unknown or redirected workspace")
        if ws.output.is_symlink() or ws.output.is_junction():
            raise RepackOutputError("Redirected output directory")
        self.identity.verify_path(extraction.source, extraction.source_identity)

    @staticmethod
    def _digest(path: Path, cancel: Event | None) -> None:
        # The template writer stores a 20-byte package digest in the last 32 bytes.
        remaining = path.stat().st_size - 32
        if remaining <= 0:
            raise RepackOutputError("Package is too short")
        digest = hashlib.sha1(usedforsecurity=False)
        with path.open("rb") as stream:
            while remaining:
                if cancel is not None and cancel.is_set():
                    raise CancelledError()
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise RepackOutputError("Truncated package")
                digest.update(chunk)
                remaining -= len(chunk)
            footer = stream.read(33)
        if len(footer) != 32 or footer[:20] == bytes(20) or footer[:20] != digest.digest():
            raise RepackOutputError("Missing or incorrect package digest")

    def publish(
        self,
        extraction: ExtractionResult,
        write: Callable[[Path], None],
        verify: Callable[[Path], ValidationResult],
        *,
        cancel: Event | None = None,
    ) -> Path:
        """Callbacks must close their files. Publication commits at the hard link."""
        self._check(extraction, cancel)
        directory = extraction.workspace.output
        directory.mkdir(exist_ok=True)
        destination = directory / "curated.pkg"
        if destination.exists() or destination.is_symlink() or destination.is_junction():
            raise FileExistsError(destination)
        with TemporaryDirectory(prefix=".build-", dir=directory) as stage:
            pending = Path(stage) / "pending.pkg"
            write(pending)
            self._check(extraction, cancel)
            if pending.resolve(strict=True) != pending or pending.stat().st_nlink != 1:
                raise RepackOutputError("Redirected or linked staged output")
            original = self.identity.capture_path(pending)
            self._digest(pending, cancel)
            result = verify(pending)
            if not result.is_valid:
                raise RepackOutputError(f"Package verification failed: {result.errors[0].code}")
            self._check(extraction, cancel)
            if pending.resolve(strict=True) != pending or pending.stat().st_nlink != 1:
                raise RepackOutputError("Staged output was redirected")
            self.identity.verify_path(pending, original)
            # No overwrite, even if another operation won the name after our initial check.
            os.link(pending, destination)
        return destination
