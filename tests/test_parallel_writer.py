import unittest
from concurrent.futures import CancelledError
from threading import Event, Lock, current_thread
from types import SimpleNamespace
from unittest.mock import patch

import test_package_builder as fixtures

from rbmanager.services import package_builder
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.repack_inputs import RepackInputs
from rbmanager.services.worker_allocator import WorkerAllocator
from rbmanager.vendor.pykg import engine


class TestParallelWriter(unittest.TestCase):
    def setUp(self):
        case = fixtures.TestPackageBuilder()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.case = case
        self.prepared = case.prepare("one_v2", "two_v2")
        self.builder = PackageBuilder(case.manager, chunk_size=17)
        self.workspace = case.extraction.workspace
        self.owner = current_thread()

        # Force the scheduling decision even on single-core or Python-only CI.
        self.backend = SimpleNamespace(is_native=True)
        self.enterContext(patch.object(package_builder, "get_backend", return_value=self.backend))
        self.enterContext(patch.object(WorkerAllocator, "available_cpus", return_value=4))

    def watch_writer(self, transform):
        original = engine.repack_pkg

        def watch(*args, **kwargs):
            with patch.object(engine, "crypt_stream", transform):
                return original(*args, **kwargs)

        return patch.object(engine, "repack_pkg", watch)

    def test_reordered_workers_match_sequential_bytes(self):
        reference = self.case.source.with_name("reference.pkg")
        engine.repack_pkg(
            self.workspace.curated,
            self.case.source,
            reference,
            verified_inputs=RepackInputs(self.case.manager, self.prepared),
        )
        started = Lock()
        finished = Event()
        original = engine.crypt_stream

        def delayed(header, data, position):
            if current_thread() is self.owner:
                return original(header, data, position)
            if started.acquire(blocking=False):
                self.assertTrue(finished.wait(5))
                return original(header, data, position)
            result = original(header, data, position)
            finished.set()
            return result

        with self.watch_writer(delayed):
            output = self.builder.build(self.prepared)
        self.assertTrue(finished.is_set())
        self.assertEqual(output.read_bytes(), reference.read_bytes())

    def test_worker_failure(self):
        original = engine.crypt_stream

        def fail(header, data, position):
            if current_thread() is not self.owner:
                raise RuntimeError("worker failed")
            return original(header, data, position)

        with (
            self.watch_writer(fail),
            self.assertRaisesRegex(RuntimeError, "worker failed"),
        ):
            self.builder.build(self.prepared)
        self.assertEqual(list(self.workspace.output.iterdir()), [])

    def test_cancel_during_write(self):
        cancel = Event()
        original = engine.crypt_stream

        def stop(header, data, position):
            if current_thread() is not self.owner:
                cancel.set()
            return original(header, data, position)

        with self.watch_writer(stop), self.assertRaises(CancelledError):
            self.builder.build(self.prepared, cancel=cancel)
        self.assertEqual(list(self.workspace.output.iterdir()), [])

    def test_python_fallback(self):
        self.backend.is_native = False
        self.check_serial()

    def test_budget_limits_writer(self):
        self.builder = PackageBuilder(self.case.manager, chunk_size=17, memory_budget=128)
        self.check_serial()

    def check_serial(self):
        original = engine.repack_pkg

        def check(*args, **kwargs):
            self.assertEqual(kwargs["writer_executor"].allocation.workers, 1)
            return original(*args, **kwargs)

        with patch.object(engine, "repack_pkg", check):
            self.assertTrue(self.builder.build(self.prepared).is_file())
