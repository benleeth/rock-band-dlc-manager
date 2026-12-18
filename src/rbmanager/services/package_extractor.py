from pathlib import Path, PurePosixPath

from rbmanager.models.extraction_result import ExtractionResult
from rbmanager.services.extraction_verifier import ExtractionVerifier
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_payload_reader import PackagePayloadReader
from rbmanager.services.package_validator import PackageValidator
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.services.workspace_manager import WorkspaceManager


class ExtractionError(RuntimeError):
    pass


class PackageExtractor:
    def __init__(self, workspace_manager: WorkspaceManager):
        self.identity_service = SourceIdentityService()
        self.inspector = PackageInspector()
        self.payload_reader = PackagePayloadReader()
        self.verifier = ExtractionVerifier()
        self.workspace_manager = workspace_manager

    @staticmethod
    def _is_redirected(path: Path) -> bool:
        return path.is_symlink() or path.is_junction()

    def _destination_path(
        self,
        root: Path,
        name: str,
    ) -> Path:
        if not PackageValidator.is_safe_path(name):
            raise ExtractionError(f"Unsafe extraction path: {name}")

        if self._is_redirected(root):
            raise ExtractionError(f"Redirected extraction root: {root}")

        destination = root

        for part in PurePosixPath(name).parts:
            destination = destination / part

            if self._is_redirected(destination):
                raise ExtractionError(f"Redirected extraction path: {name}")

        if not destination.resolve().is_relative_to(root.resolve()):
            raise ExtractionError(f"Extraction path escapes destination: {name}")

        return destination

    def extract(self, source: Path) -> ExtractionResult:
        source = source.resolve(strict=True)

        with source.open("rb") as stream:
            identity = self.identity_service.capture(stream)

            inspection = self.inspector.inspect(stream)

            if not inspection.is_valid:
                details = "; ".join(
                    f"{error.code}: {error.message}" for error in inspection.validation.errors
                )

                raise ExtractionError(f"Package inspection failed: {details}")

            if inspection.header is None:
                raise ExtractionError("Validated package header is unavailable.")

            self.identity_service.verify(stream, identity)
            self.identity_service.verify_path(source, identity)

            workspace = self.workspace_manager.create()

            files_written = 0
            expected_directories: set[str] = set()
            bytes_written = 0

            try:
                destination = workspace.extracted
                destination.mkdir(exist_ok=False)

                for item in inspection.items:
                    target = self._destination_path(
                        destination,
                        item.name,
                    )

                    # Account for implicitly created parent directories.
                    for parent in PurePosixPath(item.name).parents:
                        if parent != PurePosixPath("."):
                            expected_directories.add(parent.as_posix())

                    if item.is_directory:
                        expected_directories.add(item.name)

                        target.mkdir(
                            parents=True,
                            exist_ok=True,
                        )

                        continue

                    if not item.is_file:
                        raise ExtractionError(f"Unsupported item type: {item.name}")

                    target.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )

                    file_bytes = 0

                    with target.open("xb") as output:
                        for chunk in self.payload_reader.iter_chunks(
                            stream,
                            inspection.header,
                            item,
                        ):
                            written = output.write(chunk)

                            if written != len(chunk):
                                raise ExtractionError(f"Incomplete write: {item.name}")

                            file_bytes += written

                    if file_bytes != item.data_size:
                        raise ExtractionError(f"Extracted size mismatch: {item.name}")

                    files_written += 1
                    bytes_written += file_bytes

                # Independently verify the extracted filesystem.
                verification = self.verifier.validate(
                    destination,
                    inspection.items,
                )

                if not verification.is_valid:
                    details = "; ".join(
                        f"{error.code}: {error.path}" for error in verification.errors
                    )

                    raise ExtractionError(f"Extraction verification failed: {details}")

                # Confirm the source remained unchanged.
                self.identity_service.verify(
                    stream,
                    identity,
                )

                self.identity_service.verify_path(
                    source,
                    identity,
                )

                return ExtractionResult(
                    source=source,
                    source_identity=identity,
                    workspace=workspace,
                    inspection=inspection,
                    files_written=files_written,
                    directories_created=len(expected_directories),
                    bytes_written=bytes_written,
                )

            except BaseException as exc:
                try:
                    self.workspace_manager.cleanup(workspace)
                except Exception as cleanup_error:
                    exc.add_note(f"Workspace cleanup failed: {cleanup_error}")
                    exc.add_note(f"Remaining workspace: {workspace.root}")

                raise
