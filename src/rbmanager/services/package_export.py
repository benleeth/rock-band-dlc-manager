"""Build privately on the destination volume and publish without replacing any file."""

import os
import shutil
from concurrent.futures import CancelledError
from pathlib import Path
from tempfile import TemporaryDirectory

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.services.workspace_manager import WorkspaceManager

FAT32_MAX = 2**32 - 1


def check_output_size(size, limit):
    if limit is not None and size > limit:
        raise ValueError(
            f"Verified package exceeds the limit by {size - limit:,} bytes. "
            "Exclude more songs and export again."
        )


def export_selection(
    source, identity, identifiers, destination, mode, cancel, progress, *, limit=None
):
    def stage(message):
        progress(message)
        if cancel.is_set():
            raise CancelledError()

    if not identifiers:
        raise ValueError("Select at least one song.")
    if destination.suffix.lower() != ".pkg":
        raise ValueError("Choose a .pkg filename.")
    destination = destination.parent.resolve(strict=True) / destination.name
    if os.path.lexists(destination):
        raise FileExistsError(f"Choose a new filename. Already exists: {destination}")
    verifier = SourceIdentityService()
    verifier.verify_path(source, identity)
    stage("Extracting and checking the source…")
    required = 3 * identity.size + 256 * 1024**2
    if shutil.disk_usage(destination.parent).free < required:
        raise OSError(f"Allow {required / 1024**3:.2f} GiB free on the destination drive.")
    with TemporaryDirectory(dir=destination.parent, prefix=".rbmanager-") as temp:
        manager = WorkspaceManager(Path(temp))
        original = PackageExtractor(manager).extract(source, mode=mode, cancel_event=cancel)
        try:
            if original.source_identity != identity:
                raise RuntimeError("Source changed. Reopen the package.")
            stage("Preparing selected songs…")
            curator = CurationVerifier(manager)
            plan = curator.plan(original, identifiers)
            if tuple(song.identifier for song in plan.retained_songs) != tuple(identifiers):
                raise ValueError("The selection no longer matches the source.")
            curator.curate(original, plan)
            stage("Checking selected files…")
            prepared = PrepackagingValidator(manager).prepare(original, plan)
            stage("Building and verifying the package…")
            output = PackageBuilder(manager, mode=mode).build(prepared, cancel=cancel)
            verifier.verify_path(source, identity)
            check_output_size(output.stat().st_size, limit)
            stage("Saving verified package…")
            os.link(output, destination)
        finally:
            manager.cleanup(original.workspace)
