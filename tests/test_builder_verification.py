import unittest
from concurrent.futures import CancelledError
from contextlib import contextmanager
from threading import Event
from unittest.mock import patch

import test_package_builder as fixtures

from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.repack_output import RepackOutputError


class TestBuilderVerification(unittest.TestCase):
    def setUp(self):
        case = fixtures.TestPackageBuilder()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.case = case
        self.prepared = case.prepare("one_v2", "two_v2")
        self.builder = PackageBuilder(case.manager, chunk_size=16)
        self.reader = self.builder.reader

    def test_mixed_readers(self):
        with (
            patch.object(self.reader, "iter_chunks", wraps=self.reader.iter_chunks) as small,
            patch.object(self.reader, "parallel_chunks", wraps=self.reader.parallel_chunks) as big,
        ):
            output = self.builder.build(self.prepared)
        self.assertTrue(output.is_file())
        self.assertTrue(small.called)
        self.assertTrue(big.called)
        self.assertEqual(big.call_count + small.call_count, len(self.prepared.files))
        self.assertEqual(big.call_args.kwargs["mode"], ExecutionMode.AUTO)

    def test_modes(self):
        for mode in ExecutionMode:
            with self.subTest(mode=mode):
                builder = PackageBuilder(self.case.manager, mode=mode, chunk_size=17)
                path = builder.build(self.prepared)
                data = path.read_bytes()
                if mode == next(iter(ExecutionMode)):
                    self.reference = data
                self.assertEqual(data, self.reference)
                path.unlink()

    def test_corruption(self):
        @contextmanager
        def wrong(*args, **kwargs):
            yield iter([b"incorrect"])

        with (
            patch.object(self.reader, "parallel_chunks", wrong),
            self.assertRaisesRegex(RepackOutputError, "payload mismatch"),
        ):
            self.builder.build(self.prepared)
        self.assertEqual(list(self.case.extraction.workspace.output.iterdir()), [])

    def test_cancel_mid_verification(self):
        event = Event()

        @contextmanager
        def interrupt(*args, **kwargs):
            self.assertIs(kwargs["cancel_event"], event)
            event.set()
            yield iter([b"chunk"])

        with (
            patch.object(self.reader, "parallel_chunks", interrupt),
            self.assertRaises(CancelledError),
        ):
            self.builder.build(self.prepared, cancel=event)
        self.assertEqual(list(self.case.extraction.workspace.output.iterdir()), [])

    def test_memory_limit(self):
        with self.assertRaises(ValueError):
            PackageBuilder(self.case.manager, memory_budget=1)

    def test_invalid_chunk_size(self):
        with self.assertRaises(ValueError):
            PackageBuilder(self.case.manager, chunk_size=0)
