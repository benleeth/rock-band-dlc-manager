"""Exercise the prepackaging checkpoint in a disposable workspace."""

import argparse
import tempfile
from pathlib import Path

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.curator import CurationError
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.workspace_manager import WorkspaceManager


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    from rbmanager.services.package_extractor import PackageExtractor

    with tempfile.TemporaryDirectory() as temp:
        manager = WorkspaceManager(Path(temp))
        curator = CurationVerifier(manager)
        validator = PrepackagingValidator(manager)
        extraction = PackageExtractor(manager).extract(args.source)
        try:
            song = extraction.inspection.songs[0]
            plan = curator.plan(extraction, [song.identifier])
            curator.curate(extraction, plan)
            prepared = validator.prepare(extraction, plan)
            result = validator.validate(prepared)
            print(
                f"PASS {song.title} | {len(prepared.files)} files | {result.warning_count} warnings"
            )
            asset = next(f.name for f in prepared.files if f.name.endswith(".mogg"))
            for root in (extraction.workspace.curated, extraction.workspace.extracted):
                with (root / asset).open("r+b") as stream:
                    byte = stream.read(1)[0]
                    stream.seek(0)
                    stream.write(bytes([byte ^ 1]))
            try:
                validator.validate(prepared)
            except CurationError as exc:
                if "since preparation" not in str(exc):
                    raise
                print(f"PASS matching edits rejected | {exc}")
            else:
                raise RuntimeError("Matching edits were accepted")
        finally:
            manager.cleanup(extraction.workspace)
        if extraction.workspace.root.exists():
            raise RuntimeError("Cleanup failed")
        print("PASS workspace cleanup")


if __name__ == "__main__":
    main()
