import threading
import unittest
from concurrent.futures import CancelledError, ThreadPoolExecutor
from unittest.mock import patch

from rbmanager.services.bounded_executor import BoundedExecutor
from rbmanager.services.worker_allocator import WorkerAllocation


def make_executor(workers):
    return BoundedExecutor(WorkerAllocation(workers, 256 * 1024))


class TestBoundedExecutor(unittest.TestCase):
    def test_order_and_completeness(self):
        for workers in (1, 2, 4):
            with self.subTest(workers=workers):
                with make_executor(workers).map_ordered(lambda n: n * n, range(100)) as results:
                    self.assertEqual(list(results), [n * n for n in range(100)])

    def test_completion_order_does_not_change_result_order(self):
        second_finished = threading.Event()

        def work(n):
            if n == 0:
                if not second_finished.wait(5):
                    raise RuntimeError("Second task did not run concurrently.")
            else:
                second_finished.set()
            return n

        with make_executor(2).map_ordered(work, [0, 1]) as results:
            self.assertEqual(list(results), [0, 1])

    def test_empty_workloads(self):
        for workers in (0, 1, 4):
            with self.subTest(workers=workers):
                with make_executor(workers).map_ordered(str, []) as results:
                    self.assertEqual(list(results), [])

    def test_zero_workers_reject_nonempty_workload(self):
        with make_executor(0).map_ordered(str, [1]) as results:
            with self.assertRaises(ValueError):
                next(results)

    def test_invalid_allocations(self):
        for allocation in (
            WorkerAllocation(-1, 1),
            WorkerAllocation(True, 1),
            WorkerAllocation(1, 0),
            WorkerAllocation(1, True),
        ):
            with self.subTest(allocation=allocation):
                with self.assertRaises(ValueError):
                    BoundedExecutor(allocation)
        with self.assertRaises(TypeError):
            BoundedExecutor(None)

    def test_sequential_mode_uses_caller_and_no_pool(self):
        caller = threading.get_ident()
        with patch("rbmanager.services.bounded_executor.ThreadPoolExecutor") as pool:
            with make_executor(1).map_ordered(lambda _: threading.get_ident(), range(5)) as results:
                self.assertEqual(list(results), [caller] * 5)
            pool.assert_not_called()

    def test_lazy_input_and_bounded_prefetch(self):
        produced = []
        caller = threading.get_ident()

        def source():
            for n in range(100):
                self.assertEqual(threading.get_ident(), caller)
                produced.append(n)
                yield n

        executor = make_executor(3)
        with executor.map_ordered(str, source()) as results:
            self.assertEqual(produced, [])
            for n in range(20):
                self.assertEqual(next(results), str(n))
                self.assertLessEqual(len(produced), n + executor.allocation.max_pending)
            self.assertEqual(len(produced), 20 + executor.allocation.max_pending - 1)

    def test_sequential_no_prefetch(self):
        produced = []

        def source():
            for n in range(5):
                produced.append(n)
                yield n

        with make_executor(1).map_ordered(str, source()) as results:
            self.assertEqual(next(results), "0")
            self.assertEqual(produced, [0])

    def test_worker_exception_propagates_in_order(self):
        def work(n):
            if n == 2:
                raise RuntimeError("worker failure")
            return n

        for workers in (1, 3):
            with self.subTest(workers=workers):
                with make_executor(workers).map_ordered(work, range(10)) as results:
                    self.assertEqual(next(results), 0)
                    self.assertEqual(next(results), 1)
                    with self.assertRaisesRegex(RuntimeError, "worker failure"):
                        next(results)
                    self.assertEqual(list(results), [])

    def test_worker_timeout_error_is_not_mistaken_for_poll_timeout(self):
        def work(_):
            raise TimeoutError("worker timeout")

        with make_executor(2).map_ordered(work, [1], cancel_event=threading.Event()) as results:
            with self.assertRaisesRegex(TimeoutError, "worker timeout"):
                next(results)

    def test_source_exception_propagates_and_joins_workers(self):
        threads = []
        started = threading.Event()

        def work(n):
            threads.append(threading.current_thread())
            started.set()
            return n

        def source():
            yield 0
            self.assertTrue(started.wait(5))
            raise OSError("source failure")

        with self.assertRaisesRegex(OSError, "source failure"):
            with make_executor(2).map_ordered(work, source()) as results:
                list(results)
        self.assertTrue(threads)
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_pre_cancelled_does_not_consume_input_or_start_pool(self):
        event = threading.Event()
        event.set()

        def source():
            self.fail("Cancelled operation consumed input.")
            yield 0

        for workers in (0, 1, 3):
            with self.subTest(workers=workers):
                with patch("rbmanager.services.bounded_executor.ThreadPoolExecutor") as pool:
                    with make_executor(workers).map_ordered(
                        str, source(), cancel_event=event
                    ) as results:
                        with self.assertRaises(CancelledError):
                            next(results)
                    pool.assert_not_called()

    def test_cancel_between_results(self):
        for workers in (1, 3):
            with self.subTest(workers=workers):
                event = threading.Event()
                with make_executor(workers).map_ordered(
                    str, range(100), cancel_event=event
                ) as results:
                    self.assertEqual(next(results), "0")
                    event.set()
                    with self.assertRaises(CancelledError):
                        next(results)

    def test_cancel_while_waiting_for_head_future(self):
        event = threading.Event()

        def work(n):
            if n == 0:
                event.wait(5)
            else:
                event.set()
            return n

        with make_executor(2).map_ordered(work, [0, 1], cancel_event=event) as results:
            with self.assertRaises(CancelledError):
                next(results)

    def test_early_exit_closes_results_and_joins_workers(self):
        threads = []

        def work(n):
            threads.append(threading.current_thread())
            return n

        with make_executor(2).map_ordered(work, range(100)) as results:
            self.assertEqual(next(results), 0)
        self.assertEqual(list(results), [])
        self.assertTrue(threads)
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_consumer_exception_joins_workers(self):
        threads = []

        def work(n):
            threads.append(threading.current_thread())
            return n

        with self.assertRaisesRegex(ValueError, "consumer failure"):
            with make_executor(2).map_ordered(work, range(100)) as results:
                next(results)
                raise ValueError("consumer failure")
        self.assertTrue(threads)
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_executor_can_be_reused(self):
        executor = make_executor(2)
        for _ in range(3):
            with executor.map_ordered(str, range(5)) as results:
                self.assertEqual(list(results), ["0", "1", "2", "3", "4"])

    def test_early_exit_cancels_queued_work(self):
        # Observe the actual futures from the stdlib pool. Both workers are
        # occupied when the consumer leaves, so queued futures cannot start.
        release = threading.Event()
        running = [threading.Event(), threading.Event()]
        futures = []

        class RecordingPool(ThreadPoolExecutor):
            def submit(self, fn, /, *args, **kwargs):
                future = super().submit(fn, *args, **kwargs)
                futures.append(future)
                return future

            def shutdown(self, wait=True, *, cancel_futures=False):
                # Cancel under the real pool's shutdown lock before releasing
                # running tasks; delegate the final join to the real pool.
                super().shutdown(wait=False, cancel_futures=cancel_futures)
                release.set()
                super().shutdown(wait=wait, cancel_futures=cancel_futures)

        def work(n):
            if n in (1, 2):
                running[n - 1].set()
                if not release.wait(5):
                    raise RuntimeError("Worker was not released.")
            return n

        with patch("rbmanager.services.bounded_executor.ThreadPoolExecutor", RecordingPool):
            with make_executor(2).map_ordered(work, range(20)) as results:
                self.assertEqual(next(results), 0)
                self.assertTrue(all(event.wait(5) for event in running))
            self.assertEqual(len(futures), 4)
            self.assertTrue(futures[3].cancelled())
            self.assertTrue(all(future.done() for future in futures))

    def test_unconsumed_context_never_starts_pool(self):
        with patch("rbmanager.services.bounded_executor.ThreadPoolExecutor") as pool:
            with make_executor(2).map_ordered(str, range(5)) as results:
                pass
            self.assertEqual(list(results), [])
            pool.assert_not_called()

    def test_worker_base_exception_propagates(self):
        def work(_):
            raise KeyboardInterrupt

        with make_executor(2).map_ordered(work, [1]) as results:
            with self.assertRaises(KeyboardInterrupt):
                next(results)
