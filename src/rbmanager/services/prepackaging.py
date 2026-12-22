"""Record a verified curation and recheck it immediately before packaging."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from rbmanager.models.curation_plan import CurationPlan
from rbmanager.models.extraction_result import ExtractionResult
from rbmanager.models.source_identity import SourceIdentity
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.curator import CurationError
from rbmanager.services.workspace_manager import WorkspaceManager


@dataclass(frozen=True, slots=True)
class FileRecord:
    name: str
    identity: SourceIdentity
    sha256: bytes


@dataclass(frozen=True, slots=True)
class PreparedCuration:
    extraction: ExtractionResult
    plan: CurationPlan
    validation: ValidationResult
    files: tuple[FileRecord, ...]
    directories: tuple[str, ...]


class PrepackagingValidator:
    def __init__(self, manager: WorkspaceManager):
        self.verifier = CurationVerifier(manager)

    def _record(self, root: Path, path: Path, reference: Path | bytes) -> FileRecord:
        identity = self.verifier.identity
        expected = identity.capture_path(path)
        if path.stat().st_nlink != 1:
            raise CurationError(f"Hard-linked curated file: {path}")
        with path.open("rb") as stream:
            identity.verify(stream, expected)
            fingerprint = hashlib.sha256()
            if isinstance(reference, bytes):
                if stream.read(len(reference) + 1) != reference:
                    raise CurationError("Curated DTA bytes differ from the selection")
                fingerprint.update(reference)
            else:
                for chunk in self.verifier._verified_chunks(reference, path, stream):
                    fingerprint.update(chunk)
            digest = fingerprint.digest()
            identity.verify(stream, expected)
        identity.verify_path(path, expected)
        return FileRecord(path.relative_to(root).as_posix(), expected, digest)

    def _snapshot(self, extraction: ExtractionResult, plan: CurationPlan) -> PreparedCuration:
        workspace = extraction.workspace
        root = workspace.curated
        if not self.verifier.manager.owns(workspace) or workspace.root.resolve() != workspace.root:
            raise CurationError("Workspace unavailable or redirected")
        validation, names, rendered = self.verifier._verify_structure(extraction, plan)
        references: dict[str, Path | bytes] = {name: plan.source / name for name in names}
        references[plan.dta_path.relative_to(plan.source).as_posix()] = rendered
        files = []
        directories = []
        for path in sorted(self.verifier.curator._entries(root)):
            if path.is_dir():
                directories.append(path.relative_to(root).as_posix())
            else:
                name = path.relative_to(root).as_posix()
                if name not in references:
                    raise CurationError(f"Unexpected curated file: {name}")
                files.append(self._record(root, path, references.pop(name)))
        if references:
            raise CurationError("Curated files disappeared during validation")
        self.verifier.identity.verify_path(extraction.source, extraction.source_identity)
        return PreparedCuration(extraction, plan, validation, tuple(files), tuple(directories))

    def prepare(self, extraction: ExtractionResult, plan: CurationPlan) -> PreparedCuration:
        """Capture an already curated selection. Keep this record outside the workspace."""
        return self._snapshot(extraction, plan)

    def validate(self, prepared: PreparedCuration) -> ValidationResult:
        """Check the current tree against the saved record without updating the baseline."""
        current = self._snapshot(prepared.extraction, prepared.plan)
        if current.directories != prepared.directories:
            raise CurationError("Curated directory list changed")
        if len(current.files) != len(prepared.files):
            raise CurationError("Curated file count changed")
        for prior, actual in zip(prepared.files, current.files, strict=True):
            if prior != actual:
                raise CurationError(f"Curated file changed since preparation: {prior.name}")
        return current.validation
