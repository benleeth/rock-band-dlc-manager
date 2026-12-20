import io
import threading
import unittest
from concurrent.futures import CancelledError
from dataclasses import replace
from unittest.mock import patch

from rbmanager.crypto import PythonCryptoBackend, create_backend
from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.models.package_item import PackageItem
from rbmanager.services.package_payload_reader import PackagePayloadReader, PayloadReadError
from rbmanager.vendor.pykg import engine

BACKEND_PATH = "rbmanager.services.package_payload_reader.get_backend"
POOL_PATH = "rbmanager.services.bounded_executor.ThreadPoolExecutor"
CPU_PATH = "rbmanager.services.worker_allocator.WorkerAllocator.available_cpus"
KEY = bytes(range(16))


class NativeLikeBackend(PythonCryptoBackend):
    """Exercise scheduling even when the optional extension is unavailable."""

    @property
    def is_native(self):
        return True


class OwnedStream(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.owner = threading.get_ident()
        self.reads = []
        self.seeks = []

    def read(self, size=-1):
        if threading.get_ident() != self.owner:
            raise AssertionError("Worker accessed the stream.")
        self.reads.append((self.tell(), size))
        return super().read(size)

    def seek(self, offset, whence=0):
        if threading.get_ident() != self.owner:
            raise AssertionError("Worker sought the stream.")
        self.seeks.append((offset, whence))
        return super().seek(offset, whence)


def make_payload(offset=0, size=113, *, retail=False):
    data = bytes(n % 251 for n in range(offset + size))
    header = {
        "release_type": 0x8000 if retail else engine.PKG_RELEASE_TYPE_DEBUG,
        "data_offset": 37,
        "data_size": len(data),
        "qa_digest": KEY,
        "iv": bytes(range(16, 32)),
    }
    if retail:
        ciphertext = engine.crypt_stream(header, data.ljust(engine.align16(len(data)), b"\0"), 0)[
            : len(data)
        ]
    else:
        ciphertext = PythonCryptoBackend().debug_crypt(KEY, 0, data)

    stream = OwnedStream(b"\0" * header["data_offset"] + ciphertext)
    item = PackageItem("test.mogg", offset, size, 0x80000003)
    return stream, header, item, data[offset:]


class TestParallelPayloadReader(unittest.TestCase):
    def setUp(self):
        self.reader = PackagePayloadReader()
        cpu_patch = patch(CPU_PATH, return_value=8)
        cpu_patch.start()
        self.addCleanup(cpu_patch.stop)

    def test_chunk_boundaries_and_order(self):
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            for offset in (0, 1, 15, 16, 17):
                for size in (0, 1, 16, 17, 113):
                    for chunk_size in (1, 7, 16, 31, 64):
                        with self.subTest(offset=offset, size=size, chunk_size=chunk_size):
                            stream, header, item, expected = make_payload(offset, size)
                            with self.reader.parallel_chunks(
                                stream, header, item, chunk_size=chunk_size
                            ) as results:
                                chunks = list(results)
                            self.assertEqual(b"".join(chunks), expected)
                            self.assertEqual(
                                [len(chunk) for chunk in chunks],
                                [min(chunk_size, size - n) for n in range(0, size, chunk_size)],
                            )
                            self.assertFalse(stream.closed)
                            for start, length in stream.reads:
                                self.assertLessEqual(
                                    start + length, header["data_offset"] + offset + size
                                )

    def test_native_extension_matches_independent_python_reference(self):
        backend = create_backend()
        if not backend.is_native:
            self.skipTest("Optional native extension is unavailable.")

        stream, header, item, expected = make_payload(15, 1024 * 1024 + 7)
        with patch(BACKEND_PATH, return_value=backend):
            with self.reader.parallel_chunks(stream, header, item) as results:
                actual = b"".join(results)
        self.assertEqual(actual, expected)

    def test_all_execution_modes(self):
        for mode in ExecutionMode:
            with self.subTest(mode=mode):
                stream, header, item, expected = make_payload(0, 4096)
                with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
                    with self.reader.parallel_chunks(
                        stream, header, item, chunk_size=256, mode=mode
                    ) as results:
                        self.assertEqual(b"".join(results), expected)

    def test_real_concurrent_decryption_and_caller_only_reads(self):
        barrier = threading.Barrier(2)
        threads = set()

        class ConcurrentBackend(NativeLikeBackend):
            def debug_crypt(self, key, first_block, data):
                threads.add(threading.get_ident())
                barrier.wait(timeout=5)
                return super().debug_crypt(key, first_block, data)

        stream, header, item, expected = make_payload(0, 32)
        with patch(BACKEND_PATH, return_value=ConcurrentBackend()):
            with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                self.assertEqual(b"".join(results), expected)

        self.assertEqual(len(threads), 2)
        self.assertNotIn(stream.owner, threads)
        self.assertEqual(stream.reads, [(37, 16), (53, 16)])

    def test_backend_selected_once(self):
        stream, header, item, expected = make_payload()
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()) as select:
            with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                self.assertEqual(b"".join(results), expected)
            select.assert_called_once_with()

    def test_fallback_uses_no_pool(self):
        stream, header, item, expected = make_payload(3, 113)
        with (
            patch(BACKEND_PATH, return_value=PythonCryptoBackend()),
            patch(POOL_PATH) as pool,
        ):
            with self.reader.parallel_chunks(
                stream, header, item, chunk_size=16, mode=ExecutionMode.MAX
            ) as results:
                self.assertEqual(b"".join(results), expected)
            pool.assert_not_called()

    def test_retail_uses_no_pool_or_debug_backend(self):
        for offset in (0, 15, 17):
            with self.subTest(offset=offset):
                stream, header, item, expected = make_payload(offset, 113, retail=True)
                with patch(BACKEND_PATH) as select, patch(POOL_PATH) as pool:
                    with self.reader.parallel_chunks(
                        stream, header, item, chunk_size=31
                    ) as results:
                        self.assertEqual(b"".join(results), expected)
                    select.assert_not_called()
                    pool.assert_not_called()

    def test_empty_payload_does_not_read_or_select_backend(self):
        stream, header, item, _ = make_payload(size=0)
        with patch(BACKEND_PATH) as select, patch(POOL_PATH) as pool:
            with self.reader.parallel_chunks(stream, header, item) as results:
                self.assertEqual(list(results), [])
            select.assert_not_called()
            pool.assert_not_called()
        self.assertEqual(stream.reads, [])

    def test_invalid_item_rejected_before_reads(self):
        stream, header, item, _ = make_payload()
        for invalid in (
            replace(item, flags=0x80000004),
            replace(item, data_offset=-1),
            replace(item, data_size=-1),
            replace(item, data_size=item.data_size + 1),
        ):
            with self.subTest(item=invalid):
                with self.assertRaises(PayloadReadError):
                    with self.reader.parallel_chunks(stream, header, invalid):
                        pass
        self.assertEqual(stream.reads, [])

    def test_invalid_chunk_sizes(self):
        stream, header, item, _ = make_payload()
        for size in (0, -1, True, 1.5, self.reader.MAX_READ_SIZE + 1):
            with self.subTest(size=size):
                with self.assertRaises(PayloadReadError):
                    with self.reader.parallel_chunks(stream, header, item, chunk_size=size):
                        pass
        self.assertEqual(stream.reads, [])

    def test_memory_limit_accounts_for_alignment(self):
        stream, header, item, expected = make_payload(1, 128)
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()), patch(POOL_PATH) as pool:
            # 16-byte chunks with a one-byte alignment prefix need a
            # 32-byte conservative allocation. 128 bytes permits one worker.
            with self.reader.parallel_chunks(
                stream, header, item, chunk_size=16, memory_budget=128
            ) as results:
                self.assertEqual(b"".join(results), expected)
            pool.assert_not_called()

    def test_insufficient_memory_rejected(self):
        stream, header, item, _ = make_payload(1, 128)
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.assertRaisesRegex(ValueError, "Memory budget"):
                with self.reader.parallel_chunks(
                    stream, header, item, chunk_size=16, memory_budget=127
                ):
                    pass
        self.assertEqual(stream.reads, [])

    def test_backpressure_and_early_exit(self):
        stream, header, item, expected = make_payload(0, 1024)
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.reader.parallel_chunks(
                stream, header, item, chunk_size=16, mode=ExecutionMode.LOW
            ) as results:
                self.assertEqual(stream.reads, [])
                self.assertEqual(next(results), expected[:16])
                self.assertEqual(len(stream.reads), 4)
            self.assertEqual(list(results), [])
        self.assertEqual(len(stream.reads), 4)

    def test_truncated_ciphertext(self):
        stream, header, item, _ = make_payload(0, 113)
        stream.truncate(header["data_offset"] + item.data_size - 1)
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.assertRaisesRegex(PayloadReadError, "Encrypted payload is incomplete"):
                with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                    list(results)

    def test_short_decryption_rejected(self):
        class ShortBackend(NativeLikeBackend):
            def debug_crypt(self, key, first_block, data):
                return b""

        stream, header, item, _ = make_payload()
        with patch(BACKEND_PATH, return_value=ShortBackend()):
            with self.assertRaisesRegex(PayloadReadError, "Decrypted payload is incomplete"):
                with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                    list(results)

    def test_worker_failure_propagates(self):
        class BrokenBackend(NativeLikeBackend):
            def debug_crypt(self, key, first_block, data):
                raise RuntimeError("crypto failure")

        stream, header, item, _ = make_payload()
        with patch(BACKEND_PATH, return_value=BrokenBackend()):
            with self.assertRaisesRegex(RuntimeError, "crypto failure"):
                with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                    list(results)

    def test_pre_cancelled_does_not_read(self):
        stream, header, item, _ = make_payload()
        cancel = threading.Event()
        cancel.set()
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.assertRaises(CancelledError):
                with self.reader.parallel_chunks(
                    stream, header, item, cancel_event=cancel
                ) as results:
                    list(results)
        self.assertEqual(stream.reads, [])

    def test_cancel_between_chunks(self):
        stream, header, item, expected = make_payload(0, 1024)
        cancel = threading.Event()
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.reader.parallel_chunks(
                stream, header, item, chunk_size=16, cancel_event=cancel
            ) as results:
                self.assertEqual(next(results), expected[:16])
                read_count = len(stream.reads)
                cancel.set()
                with self.assertRaises(CancelledError):
                    next(results)
        self.assertEqual(len(stream.reads), read_count)

    def test_header_snapshot(self):
        stream, header, item, expected = make_payload()
        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                header["qa_digest"] = b"\xff" * 16
                header["data_offset"] = 0
                self.assertEqual(b"".join(results), expected)

    def test_matches_existing_stream_reader(self):
        for offset in (0, 15, 17):
            with self.subTest(offset=offset):
                stream, header, item, expected = make_payload(offset, 113)
                sequential = list(self.reader.iter_chunks(stream, header, item, chunk_size=31))
                with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
                    with self.reader.parallel_chunks(
                        stream, header, item, chunk_size=31
                    ) as results:
                        self.assertEqual(list(results), sequential)
                self.assertEqual(b"".join(sequential), expected)

    def test_large_absolute_counter_across_32_bit_boundary(self):
        # Simulate a sparse package region without allocating a huge fixture.
        start = (2**32 - 1) * 16
        plaintext = bytes(range(97))
        encrypted = PythonCryptoBackend().debug_crypt(KEY, start // 16, plaintext)
        header = {
            "release_type": engine.PKG_RELEASE_TYPE_DEBUG,
            "data_offset": 37,
            "data_size": start + len(encrypted),
            "qa_digest": KEY,
        }

        class SparseStream(io.BytesIO):
            def seek(self, offset, whence=0):
                if whence != 0:
                    raise AssertionError("Expected absolute seek.")
                return super().seek(offset - 37 - start)

        stream = SparseStream(encrypted)
        item = PackageItem("large.mogg", start + 3, 94, 0x80000003)

        with patch(BACKEND_PATH, return_value=NativeLikeBackend()):
            with self.reader.parallel_chunks(stream, header, item, chunk_size=16) as results:
                self.assertEqual(b"".join(results), plaintext[3:])
