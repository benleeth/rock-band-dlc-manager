import os
from dataclasses import dataclass

from rbmanager.models.execution_mode import ExecutionMode


@dataclass(frozen=True, slots=True)
class WorkerAllocation:
    workers: int
    chunk_size: int

    @property
    def max_pending(self) -> int:
        return self.workers * 2

    @property
    def payload_budget(self) -> int:
        return self.max_pending * self.chunk_size * 2


class WorkerAllocator:
    DEFAULT_CHUNK_SIZE = 256 * 1024
    DEFAULT_MEMORY_BUDGET = 32 * 1024**2

    @staticmethod
    def available_cpus() -> int:
        process_count = getattr(os, "process_cpu_count", None)
        count = process_count() if process_count is not None else None
        return max(1, count if count is not None else (os.cpu_count() or 1))

    def allocate(
        self,
        *,
        mode: ExecutionMode = ExecutionMode.AUTO,
        is_native: bool,
        task_count: int,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        memory_budget: int = DEFAULT_MEMORY_BUDGET,
        available_cpus: int | None = None,
    ) -> WorkerAllocation:
        if not isinstance(mode, ExecutionMode):
            raise ValueError("Invalid execution mode.")
        if not isinstance(is_native, bool):
            raise ValueError("is_native must be a boolean.")
        for name, value, minimum in (
            ("task_count", task_count, 0),
            ("chunk_size", chunk_size, 1),
            ("memory_budget", memory_budget, 1),
        ):
            if type(value) is not int or value < minimum:
                raise ValueError(f"{name} must be an integer >= {minimum}.")
        cpus = self.available_cpus() if available_cpus is None else available_cpus
        if type(cpus) is not int or cpus < 1:
            raise ValueError("available_cpus must be a positive integer.")
        if task_count == 0:
            return WorkerAllocation(0, chunk_size)
        memory_limit = memory_budget // (4 * chunk_size)
        if memory_limit < 1:
            raise ValueError("Memory budget cannot accommodate one worker.")
        match mode:
            case ExecutionMode.LOW:
                limit = max(1, cpus // 4)
            case ExecutionMode.AUTO:
                limit = max(1, cpus // 2 if cpus < 6 else cpus * 3 // 4)
            case ExecutionMode.MAX:
                limit = max(1, cpus - 1)
        workers = min(limit if is_native else 1, task_count, memory_limit)
        return WorkerAllocation(workers, chunk_size)
