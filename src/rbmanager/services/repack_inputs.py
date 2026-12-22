"""Read only prepared files, checking every complete pass independently."""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass

from rbmanager.services.curator import CurationError
from rbmanager.services.prepackaging import PrepackagingValidator, PreparedCuration
from rbmanager.services.workspace_manager import WorkspaceManager


@dataclass(frozen=True, slots=True)
class RepackEntry:
    name: str
    size: int
    flags: int
    is_directory: bool


class RepackInputs:
    """The consumer must exhaust each stream and discard partial output on failure."""

    def __init__(self, manager: WorkspaceManager, prepared: PreparedCuration):
        self._validator = PrepackagingValidator(manager)
        self._prepared = prepared
        self.validation = self._validator.validate(prepared)
        self._files = {record.name: record for record in prepared.files}
        directories = set(prepared.directories)
        entries = []
        for item in prepared.extraction.inspection.items:
            if item.is_directory and item.name in directories:
                entries.append(RepackEntry(item.name, 0, item.flags, True))
            elif item.is_file and item.name in self._files:
                size = self._files[item.name].identity.size
                entries.append(RepackEntry(item.name, size, item.flags, False))
        names = [entry.name for entry in entries]
        if len(names) != len(set(names)) or not self._files.keys() <= set(names):
            raise CurationError("Ambiguous or incomplete template inventory")
        self.entries = tuple(entries)

    def _check_workspace(self):
        workspace = self._prepared.extraction.workspace
        manager = self._validator.verifier.manager
        if not manager.owns(workspace) or workspace.root.resolve() != workspace.root:
            raise CurationError("Workspace unavailable or redirected")

    def chunks(self, name: str, chunk_size: int = 256 * 1024) -> Iterator[bytes]:
        if chunk_size <= 0:
            raise ValueError("Chunk size must be positive")
        if name not in self._files:
            raise CurationError(f"Unapproved file: {name}")
        self._check_workspace()
        record = self._files[name]
        root = self._prepared.extraction.workspace.curated
        target = root / name
        if target.resolve(strict=True) != target or target.stat().st_nlink != 1:
            raise CurationError(f"Redirected or linked file: {name}")
        identity = self._validator.verifier.identity
        digest = hashlib.sha256()
        remaining = record.identity.size
        with target.open("rb") as stream:
            identity.verify(stream, record.identity)
            while remaining:
                data = stream.read(min(remaining, chunk_size))
                if not data:
                    raise CurationError(f"Unexpected end of file: {name}")
                remaining -= len(data)
                digest.update(data)
                yield data
            if stream.read(1) or digest.digest() != record.sha256:
                raise CurationError(f"Content changed during read: {name}")
            identity.verify(stream, record.identity)
        self._check_workspace()
        identity.verify_path(target, record.identity)

    def revalidate(self):
        return self._validator.validate(self._prepared)
