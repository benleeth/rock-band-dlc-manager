import hashlib
from concurrent.futures import CancelledError
from contextlib import nullcontext
from pathlib import Path
from threading import Event

from rbmanager.crypto import get_backend
from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.bounded_executor import BoundedExecutor
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_payload_reader import PackagePayloadReader
from rbmanager.services.prepackaging import PreparedCuration
from rbmanager.services.repack_inputs import RepackInputs
from rbmanager.services.repack_output import RepackOutput, RepackOutputError
from rbmanager.services.worker_allocator import WorkerAllocator
from rbmanager.services.workspace_manager import WorkspaceManager
from rbmanager.vendor.pykg import engine


class PackageBuilder:
    """Rebuild one prepared selection inside its active workspace."""

    def __init__(
        self,
        manager: WorkspaceManager,
        *,
        mode: ExecutionMode = ExecutionMode.AUTO,
        chunk_size: int = PackagePayloadReader.DEFAULT_CHUNK_SIZE,
        memory_budget: int = WorkerAllocator.DEFAULT_MEMORY_BUDGET,
    ):
        if type(chunk_size) is not int or not 0 < chunk_size <= PackagePayloadReader.MAX_READ_SIZE:
            raise ValueError("Invalid verification chunk size")
        WorkerAllocator().allocate(
            mode=mode,
            task_count=1,
            is_native=False,
            chunk_size=engine.align16(chunk_size),
            memory_budget=memory_budget,
        )
        self.mode = mode
        self.chunk_size = chunk_size
        self.memory_budget = memory_budget
        self.manager = manager
        self.inspector = PackageInspector()
        self.reader = PackagePayloadReader()

    def build(self, prepared: PreparedCuration, *, cancel: Event | None = None) -> Path:
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        extraction = prepared.extraction
        original = extraction.inspection
        if not original.header or original.header["release_type"] != engine.PKG_RELEASE_TYPE_DEBUG:
            raise RepackOutputError("This builder supports debug templates only")
        inputs = RepackInputs(self.manager, prepared)

        def write(path: Path):
            size = engine.align16(self.chunk_size)
            allocation = WorkerAllocator().allocate(
                mode=self.mode,
                is_native=get_backend().is_native,
                task_count=sum((entry.size + size - 1) // size for entry in inputs.entries),
                chunk_size=size,
                memory_budget=self.memory_budget,
            )
            try:
                engine.repack_pkg(
                    extraction.workspace.curated,
                    extraction.source,
                    path,
                    cancel_flag=cancel,
                    verified_inputs=inputs,
                    writer_executor=BoundedExecutor(allocation),
                )
            except InterruptedError as exc:
                if cancel is not None and cancel.is_set():
                    raise CancelledError() from exc
                raise

        def verify(path: Path) -> ValidationResult:
            expected = {file.name: file.sha256 for file in prepared.files}
            with path.open("rb") as stream:
                result = self.inspector.inspect(stream)
                if not result.is_valid:
                    return result.validation
                if not result.header or any(
                    result.header[key] != original.header[key]
                    for key in ("content_id", "release_type", "package_type")
                ):
                    raise RepackOutputError("Rebuilt package identity mismatch")
                if (
                    result.songs != prepared.plan.retained_songs
                    or result.dta_path != original.dta_path
                ):
                    raise RepackOutputError("Rebuilt song selection mismatch")
                if len(result.items) != len(inputs.entries):
                    raise RepackOutputError("Rebuilt item count mismatch")
                for item, entry in zip(result.items, inputs.entries, strict=True):
                    if (item.name, item.flags, item.data_size) != (
                        entry.name,
                        entry.flags,
                        entry.size,
                    ):
                        raise RepackOutputError(f"Rebuilt entry mismatch: {entry.name}")
                    if item.is_file:
                        digest = hashlib.sha256()
                        if item.data_size <= self.chunk_size:
                            context = nullcontext(
                                self.reader.iter_chunks(
                                    stream, result.header, item, chunk_size=self.chunk_size
                                )
                            )
                        else:
                            context = self.reader.parallel_chunks(
                                stream,
                                result.header,
                                item,
                                mode=self.mode,
                                chunk_size=self.chunk_size,
                                memory_budget=self.memory_budget,
                                cancel_event=cancel,
                            )
                        with context as chunks:
                            for chunk in chunks:
                                if cancel is not None and cancel.is_set():
                                    raise CancelledError()
                                digest.update(chunk)
                                del chunk
                        if digest.digest() != expected[item.name]:
                            raise RepackOutputError(f"Rebuilt payload mismatch: {item.name}")
            inputs.revalidate()
            return result.validation

        return RepackOutput(self.manager).publish(extraction, write, verify, cancel=cancel)
