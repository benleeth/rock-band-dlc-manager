from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from threading import Event

from rbmanager.services.worker_allocator import WorkerAllocation


class BoundedExecutor:
    """Run independent tasks in input order with bounded outstanding work."""

    CANCEL_POLL_INTERVAL = 0.05

    def __init__(self, allocation: WorkerAllocation):
        if not isinstance(allocation, WorkerAllocation):
            raise TypeError("Expected a WorkerAllocation.")
        if type(allocation.workers) is not int or allocation.workers < 0:
            raise ValueError("Worker count must be a nonnegative integer.")
        if type(allocation.chunk_size) is not int or allocation.chunk_size < 1:
            raise ValueError("Chunk size must be a positive integer.")

        self.allocation = allocation

    @staticmethod
    def _check_cancelled(cancel_event: Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("Operation cancelled.")

    @contextmanager
    def map_ordered[T, R](
        self,
        function: Callable[[T], R],
        tasks: Iterable[T],
        *,
        cancel_event: Event | None = None,
    ) -> Iterator[Iterator[R]]:
        """Yield a lazy result iterator valid only within this context.

        At most allocation.max_pending tasks are submitted but not delivered.
        The task iterable is advanced exclusively by the consuming thread.
        Exceptions propagate in input order, not completion order.

        Cancellation stops submission and cancels queued futures. Already
        running calls must finish before context exit; neither a blocked
        task producer nor a running callable can be forcibly interrupted.
        The caller owns the input iterable and any resources it uses.
        """
        results = self._iterate(function, tasks, cancel_event)
        try:
            yield results
        finally:
            results.close()

    def _iterate[T, R](
        self,
        function: Callable[[T], R],
        tasks: Iterable[T],
        cancel_event: Event | None,
    ) -> Iterator[R]:
        self._check_cancelled(cancel_event)
        source = iter(tasks)

        if self.allocation.workers == 0:
            try:
                next(source)
            except StopIteration:
                return
            raise ValueError("A zero-worker allocation requires an empty workload.")

        def execute(task: T) -> R:
            self._check_cancelled(cancel_event)
            return function(task)

        if self.allocation.workers == 1:
            while True:
                self._check_cancelled(cancel_event)
                try:
                    task = next(source)
                except StopIteration:
                    return

                result = execute(task)
                self._check_cancelled(cancel_event)
                yield result
                del result, task

        pending: deque[Future[R]] = deque()
        pool = ThreadPoolExecutor(
            max_workers=self.allocation.workers,
            thread_name_prefix="rbmanager-worker",
        )
        exhausted = False

        try:
            while True:
                while not exhausted and len(pending) < self.allocation.max_pending:
                    self._check_cancelled(cancel_event)
                    try:
                        task = next(source)
                    except StopIteration:
                        exhausted = True
                        break

                    self._check_cancelled(cancel_event)
                    pending.append(pool.submit(execute, task))
                    del task

                self._check_cancelled(cancel_event)

                if not pending:
                    return

                future = pending[0]

                if cancel_event is not None:
                    while not future.done():
                        self._check_cancelled(cancel_event)
                        wait((future,), timeout=self.CANCEL_POLL_INTERVAL)

                result = future.result()
                self._check_cancelled(cancel_event)
                pending.popleft()
                del future

                yield result
                del result

        finally:
            pool.shutdown(wait=True, cancel_futures=True)
            pending.clear()
