import shutil
from collections.abc import Iterable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import BinaryIO

from rbmanager.models.curation_plan import CurationPlan
from rbmanager.models.extraction_result import ExtractionResult
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.curator import CurationError, PackageCurator
from rbmanager.services.extraction_verifier import ExtractionVerifier
from rbmanager.services.song_asset_validator import SongAssetValidator
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.services.workspace_manager import WorkspaceManager


def require_valid(result: ValidationResult) -> None:
    if result.errors:
        issue = result.errors[0]
        raise CurationError(f"{issue.code}: {issue.message} {issue.path or ''}".strip())


class CurationVerifier:
    """Verify a selection in an active, private extraction workspace."""

    def __init__(self, manager: WorkspaceManager):
        self.manager = manager
        self.curator = PackageCurator()
        self.tree = ExtractionVerifier()
        self.identity = SourceIdentityService()

    def plan(self, extraction: ExtractionResult, identifiers: Iterable[str]) -> CurationPlan:
        workspace = extraction.workspace
        if not self.manager.owns(workspace) or workspace.root.resolve() != workspace.root:
            raise CurationError("Unknown or redirected workspace")
        self.identity.verify_path(extraction.source, extraction.source_identity)
        inspection = extraction.inspection
        if not inspection.is_valid or not inspection.dta_path or not inspection.songs:
            raise CurationError("A valid song inspection is required")
        require_valid(self.tree.validate(workspace.extracted, inspection.items))
        plan = self.curator.plan(workspace.extracted, identifiers)
        document = self.curator.parser.parse_document(plan.dta_path)
        if (
            plan.dta_path.relative_to(plan.source).as_posix() != inspection.dta_path
            or document.songs != inspection.songs
            or document.encoding != inspection.dta_encoding
        ):
            raise CurationError("Extracted metadata differs from inspection")
        return plan

    def verify(self, extraction: ExtractionResult, plan: CurationPlan) -> ValidationResult:
        assets, names, _ = self._verify_structure(extraction, plan)
        for name in names:
            target = extraction.workspace.curated / name
            with target.open("rb") as copied:
                for _ in self._verified_chunks(plan.source / name, target, copied):
                    pass
        self.identity.verify_path(extraction.source, extraction.source_identity)
        return assets

    def _verify_structure(
        self, extraction: ExtractionResult, plan: CurationPlan
    ) -> tuple[ValidationResult, tuple[str, ...], bytes]:
        """Return the files still requiring byte comparison and the expected DTA."""
        selected = {song.identifier for song in plan.retained_songs}
        if self.plan(extraction, selected) != plan:
            raise CurationError("Stale or unrelated curation plan")

        root = extraction.workspace.curated
        dta = plan.dta_path.relative_to(plan.source).as_posix()
        document = self.curator.parser.parse_document(plan.dta_path)
        rendered = self.curator.writer.render(document, selected).encode(document.encoding)
        removed = set(plan.removed_directories)
        expected = []
        for item in extraction.inspection.items:
            path = plan.source / item.name
            if path in removed or removed.intersection(path.parents):
                continue
            if item.name == dta:
                item = replace(item, data_size=len(rendered))
            expected.append(item)

        require_valid(self.tree.validate(root, expected))
        if (root / dta).read_bytes() != rendered:
            raise CurationError("Curated DTA bytes differ from the selection")
        if self.curator.parser.parse_document(root / dta).songs != plan.retained_songs:
            raise CurationError("Curated song metadata or order changed")
        assets = SongAssetValidator().validate(plan.retained_songs, expected, dta)
        require_valid(assets)

        names = tuple(item.name for item in expected if item.is_file and item.name != dta)
        return assets, names, rendered

    @staticmethod
    def _verified_chunks(source: Path, target: Path, copied: BinaryIO) -> Iterator[bytes]:
        with source.open("rb") as original:
            while True:
                chunk = copied.read(1024 * 1024)
                if chunk != original.read(1024 * 1024):
                    raise CurationError(f"Curated file differs from extraction: {target}")
                if not chunk:
                    return
                yield chunk

    def curate(self, extraction: ExtractionResult, plan: CurationPlan) -> ValidationResult:
        selected = (song.identifier for song in plan.retained_songs)
        if self.plan(extraction, selected) != plan:
            raise CurationError("Stale or unrelated curation plan")
        target = extraction.workspace.curated
        self.curator.curate(plan, target)
        try:
            return self.verify(extraction, plan)
        except BaseException:
            if self.manager.owns(extraction.workspace) and target.resolve() == target:
                shutil.rmtree(target)
            raise
