from concurrent.futures import CancelledError
from pathlib import Path, PurePosixPath
from threading import Event

from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.models.extraction_result import ExtractionResult
from rbmanager.services.extraction_verifier import ExtractionVerifier
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_payload_reader import PackagePayloadReader
from rbmanager.services.package_validator import PackageValidator
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.services.worker_allocator import WorkerAllocator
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

    @staticmethod
    def _check_cancelled(cancel_event: Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("Operation cancelled.")

    def extract(
        self,
        source: Path,
        *,
        mode: ExecutionMode = ExecutionMode.AUTO,
        chunk_size: int = PackagePayloadReader.DEFAULT_CHUNK_SIZE,
        memory_budget: int = WorkerAllocator.DEFAULT_MEMORY_BUDGET,
        cancel_event: Event | None = None,
    ) -> ExtractionResult:
        """Extract a validated package using bounded, ordered decryption.

        Cancellation is cooperative. Any cancellation or failure before
        successful completion triggers cleanup of the operation's workspace.
        """
        if not isinstance(mode, ExecutionMode):
            raise ValueError("Invalid execution mode.")
        if type(chunk_size) is not int or not 0 < chunk_size <= self.payload_reader.MAX_READ_SIZE:
            raise ValueError("Invalid payload chunk size.")
        if type(memory_budget) is not int or memory_budget < 1:
            raise ValueError("Memory budget must be a positive integer.")

        self._check_cancelled(cancel_event)
        source = source.resolve(strict=True)

        with source.open("rb") as stream:
            identity = self.identity_service.capture(stream)

            inspection = self.inspector.inspect(stream)
            self._check_cancelled(cancel_event)

            if not inspection.is_valid:
                details = "; ".join(
                    f"{error.code}: {error.message}" for error in inspection.validation.errors
                )

                raise ExtractionError(f"Package inspection failed: {details}")

            if inspection.header is None:
                raise ExtractionError("Validated package header is unavailable.")

            self.identity_service.verify(stream, identity)
            self.identity_service.verify_path(source, identity)

            self._check_cancelled(cancel_event)
            workspace = self.workspace_manager.create()

            files_written = 0
            expected_directories: set[str] = set()
            bytes_written = 0

            try:
                destination = workspace.extracted
                destination.mkdir(exist_ok=False)

                for item in inspection.items:
                    self._check_cancelled(cancel_event)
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
                        with self.payload_reader.parallel_chunks(
                            stream,
                            inspection.header,
                            item,
                            mode=mode,
                            chunk_size=chunk_size,
                            memory_budget=memory_budget,
                            cancel_event=cancel_event,
                        ) as chunks:
                            for chunk in chunks:
                                self._check_cancelled(cancel_event)
                                written = output.write(chunk)

                                if written != len(chunk):
                                    raise ExtractionError(f"Incomplete write: {item.name}")

                                file_bytes += written
                                del chunk

                    if file_bytes != item.data_size:
                        raise ExtractionError(f"Extracted size mismatch: {item.name}")

                    files_written += 1
                    bytes_written += file_bytes

                self._check_cancelled(cancel_event)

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

                self._check_cancelled(cancel_event)

                # Confirm the source remained unchanged.
                self.identity_service.verify(
                    stream,
                    identity,
                )

                self.identity_service.verify_path(
                    source,
                    identity,
                )

                self._check_cancelled(cancel_event)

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
