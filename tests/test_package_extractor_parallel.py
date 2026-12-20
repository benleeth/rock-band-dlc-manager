import tempfile
import threading
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from unittest.mock import patch

from fixtures.packages import build_dlc_package

from rbmanager.crypto import PythonCryptoBackend, create_backend
from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.package_extractor import ExtractionError, PackageExtractor
from rbmanager.services.package_payload_reader import PackagePayloadReader
from rbmanager.services.source_identity import SourceIdentityError
from rbmanager.services.workspace_manager import WorkspaceManager

BACKEND_PATH = "rbmanager.services.package_payload_reader.get_backend"
CPU_PATH = "rbmanager.services.worker_allocator.WorkerAllocator.available_cpus"
POOL_PATH = "rbmanager.services.bounded_executor.ThreadPoolExecutor"


class RecordingBackend(PythonCryptoBackend):
    def __init__(self):
        self.threads = set()

    @property
    def is_native(self):
        return True

    def debug_crypt(self, key, first_block, data):
        self.threads.add(threading.current_thread())
        return super().debug_crypt(key, first_block, data)


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in root.rglob("*")
    }


class TestPackageExtractorParallel(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.manager = WorkspaceManager(root / "workspace")
        self.extractor = PackageExtractor(self.manager)
        self.source = root / "test.pkg"
        self.source.write_bytes(build_dlc_package().getvalue())
        self.original_source = self.source.read_bytes()
        cpu_patch = patch(CPU_PATH, return_value=8)
        cpu_patch.start()
        self.addCleanup(cpu_patch.stop)

    def assert_workspace_empty(self):
        if self.manager.root.exists():
            self.assertEqual(list(self.manager.root.iterdir()), [])

    def assert_workers_stopped(self, backend):
        workers = backend.threads - {threading.current_thread()}
        self.assertTrue(workers)
        self.assertTrue(all(not worker.is_alive() for worker in workers))

    def test_modes_match_serial_extraction(self):
        with patch(BACKEND_PATH, return_value=PythonCryptoBackend()):
            serial = self.extractor.extract(self.source, chunk_size=16)

        expected = snapshot(serial.destination)
        self.assertEqual(serial.files_written, 6)
        self.assertEqual(serial.bytes_written, 375)
        self.assertEqual(serial.directories_created, 4)

        for mode in ExecutionMode:
            with self.subTest(mode=mode):
                backend = RecordingBackend()
                with patch(BACKEND_PATH, return_value=backend):
                    result = self.extractor.extract(self.source, mode=mode, chunk_size=16)
                self.assertEqual(snapshot(result.destination), expected)
                self.assertEqual(result.files_written, serial.files_written)
                self.assertEqual(result.bytes_written, serial.bytes_written)
                self.assertEqual(result.directories_created, serial.directories_created)
                self.assertEqual(result.source_identity, serial.source_identity)
                self.assert_workers_stopped(backend)
                self.manager.cleanup(result.workspace)
        self.assertEqual(self.source.read_bytes(), self.original_source)
        self.manager.cleanup(serial.workspace)
        self.assert_workspace_empty()

    def test_matches_original_sequential_payload_reader(self):
        backend = create_backend()
        with patch(BACKEND_PATH, return_value=backend):
            result = self.extractor.extract(self.source, chunk_size=17)
        with self.source.open("rb") as stream:
            for item in result.inspection.items:
                if item.is_file:
                    expected = b"".join(
                        self.extractor.payload_reader.iter_chunks(
                            stream, result.inspection.header, item
                        )
                    )
                    self.assertEqual((result.destination / item.name).read_bytes(), expected)

    def test_default_mode_and_configuration_forwarded(self):
        original = self.extractor.payload_reader.parallel_chunks
        cancel = threading.Event()
        with patch.object(
            self.extractor.payload_reader, "parallel_chunks", wraps=original
        ) as reader:
            self.extractor.extract(
                self.source, chunk_size=16, memory_budget=1024, cancel_event=cancel
            )
        self.assertEqual(reader.call_count, 6)
        for call in reader.call_args_list:
            self.assertEqual(
                call.kwargs,
                {
                    "mode": ExecutionMode.AUTO,
                    "chunk_size": 16,
                    "memory_budget": 1024,
                    "cancel_event": cancel,
                },
            )

    def test_python_fallback_never_creates_thread_pool(self):
        with patch(BACKEND_PATH, return_value=PythonCryptoBackend()), patch(POOL_PATH) as pool:
            result = self.extractor.extract(self.source, mode=ExecutionMode.MAX, chunk_size=16)
            pool.assert_not_called()
        self.assertEqual(result.bytes_written, 375)

    def test_memory_budget_can_force_sequential_execution(self):
        with patch(BACKEND_PATH, return_value=RecordingBackend()), patch(POOL_PATH) as pool:
            result = self.extractor.extract(
                self.source, mode=ExecutionMode.MAX, chunk_size=16, memory_budget=64
            )
            pool.assert_not_called()
        self.assertEqual(result.bytes_written, 375)

    def test_invalid_options_do_not_create_workspace(self):
        for options in (
            {"mode": "auto"},
            {"chunk_size": True},
            {"chunk_size": 0},
            {"chunk_size": PackagePayloadReader.MAX_READ_SIZE + 1},
            {"memory_budget": 0},
            {"memory_budget": True},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    self.extractor.extract(self.source, **options)
                self.assertFalse(self.manager.root.exists())

    def test_insufficient_payload_budget_cleans_workspace(self):
        with self.assertRaisesRegex(ValueError, "Memory budget"):
            self.extractor.extract(self.source, chunk_size=16, memory_budget=1)
        self.assert_workspace_empty()

    def test_pre_cancelled_operation_does_not_inspect_or_create_workspace(self):
        cancel = threading.Event()
        cancel.set()
        with patch.object(self.extractor.inspector, "inspect") as inspect:
            with self.assertRaises(CancelledError):
                self.extractor.extract(self.source, cancel_event=cancel)
            inspect.assert_not_called()
        self.assertFalse(self.manager.root.exists())

    def test_cancel_during_inspection_does_not_create_workspace(self):
        cancel = threading.Event()
        inspect = self.extractor.inspector.inspect

        def inspect_and_cancel(stream):
            result = inspect(stream)
            cancel.set()
            return result

        with patch.object(self.extractor.inspector, "inspect", inspect_and_cancel):
            with self.assertRaises(CancelledError):
                self.extractor.extract(self.source, cancel_event=cancel)
        self.assertFalse(self.manager.root.exists())

    def test_worker_cancellation_cleans_workspace(self):
        cancel = threading.Event()

        class CancellingBackend(RecordingBackend):
            def debug_crypt(self, key, first_block, data):
                self.threads.add(threading.current_thread())
                cancel.set()
                return super().debug_crypt(key, first_block, data)

        backend = CancellingBackend()
        with patch(BACKEND_PATH, return_value=backend):
            with self.assertRaises(CancelledError):
                self.extractor.extract(self.source, chunk_size=4, cancel_event=cancel)
        self.assert_workers_stopped(backend)
        self.assert_workspace_empty()
        self.assertEqual(self.source.read_bytes(), self.original_source)

    def test_worker_failure_joins_threads_before_cleanup(self):
        class BrokenBackend(RecordingBackend):
            def debug_crypt(self, key, first_block, data):
                self.threads.add(threading.current_thread())
                raise RuntimeError("Worker failure")

        backend = BrokenBackend()
        cleanup = self.manager.cleanup

        def check_cleanup(workspace):
            self.assert_workers_stopped(backend)
            cleanup(workspace)

        with (
            patch(BACKEND_PATH, return_value=backend),
            patch.object(self.manager, "cleanup", side_effect=check_cleanup) as clean,
        ):
            with self.assertRaisesRegex(RuntimeError, "Worker failure"):
                self.extractor.extract(self.source, chunk_size=4)
            clean.assert_called_once()
        self.assert_workspace_empty()

    def test_short_write_joins_workers_before_cleanup(self):
        backend = RecordingBackend()
        open_path = Path.open
        cleanup = self.manager.cleanup

        class ShortWriter:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.stream.close()

            def write(self, data):
                return self.stream.write(data[:-1])

        def open_short(path, mode="r", *args, **kwargs):
            stream = open_path(path, mode, *args, **kwargs)
            return ShortWriter(stream) if mode == "xb" else stream

        def check_cleanup(workspace):
            self.assert_workers_stopped(backend)
            cleanup(workspace)

        with (
            patch(BACKEND_PATH, return_value=backend),
            patch.object(Path, "open", open_short),
            patch.object(self.manager, "cleanup", side_effect=check_cleanup) as clean,
        ):
            with self.assertRaisesRegex(ExtractionError, "Incomplete write"):
                self.extractor.extract(self.source, chunk_size=4)
            clean.assert_called_once()
        self.assert_workspace_empty()
        self.assertEqual(self.source.read_bytes(), self.original_source)

    def test_cancel_during_verification_cleans_workspace(self):
        cancel = threading.Event()
        validate = self.extractor.verifier.validate

        def validate_and_cancel(root, items):
            result = validate(root, items)
            cancel.set()
            return result

        with patch.object(self.extractor.verifier, "validate", validate_and_cancel):
            with self.assertRaises(CancelledError):
                self.extractor.extract(self.source, cancel_event=cancel)
        self.assert_workspace_empty()

    def test_source_mutation_during_worker_execution_is_rejected(self):
        source = self.source
        modified = threading.Event()
        lock = threading.Lock()

        class MutatingBackend(RecordingBackend):
            def debug_crypt(self, key, first_block, data):
                with lock:
                    if not modified.is_set():
                        with source.open("ab") as stream:
                            stream.write(b"changed")
                        modified.set()
                return super().debug_crypt(key, first_block, data)

        backend = MutatingBackend()
        with patch(BACKEND_PATH, return_value=backend):
            with self.assertRaises(SourceIdentityError):
                self.extractor.extract(self.source, chunk_size=4)
        self.assertTrue(modified.is_set())
        self.assert_workers_stopped(backend)
        self.assert_workspace_empty()

    def test_failed_parallel_extraction_preserves_other_workspace(self):
        existing = self.extractor.extract(self.source)
        expected = snapshot(existing.destination)

        class BrokenBackend(RecordingBackend):
            def debug_crypt(self, key, first_block, data):
                raise RuntimeError("Second extraction failed")

        with patch(BACKEND_PATH, return_value=BrokenBackend()):
            with self.assertRaisesRegex(RuntimeError, "Second extraction failed"):
                self.extractor.extract(self.source, mode=ExecutionMode.MAX, chunk_size=4)
        self.assertEqual(snapshot(existing.destination), expected)
        self.assertTrue(self.manager.owns(existing.workspace))
        self.assertEqual(list(self.manager.root.iterdir()), [existing.workspace.root])
