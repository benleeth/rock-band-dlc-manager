import os

import pytest

from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.worker_allocator import WorkerAllocator


@pytest.mark.parametrize(
    ("cpus", "expected"),
    [
        (1, (1, 1, 1)),
        (2, (1, 1, 1)),
        (4, (1, 2, 3)),
        (5, (1, 2, 4)),
        (6, (1, 4, 5)),
        (8, (2, 6, 7)),
        (10, (2, 7, 9)),
        (16, (4, 12, 15)),
        (32, (8, 24, 31)),
        (64, (16, 48, 63)),
    ],
)
def test_mode_limits(cpus, expected):
    allocator = WorkerAllocator()
    for mode, count in zip(ExecutionMode, expected, strict=True):
        result = allocator.allocate(
            mode=mode,
            is_native=True,
            task_count=1000,
            available_cpus=cpus,
            memory_budget=128 * 1024**2,
        )
        assert result.workers == count
        assert result.max_pending == count * 2


@pytest.mark.parametrize("mode", list(ExecutionMode))
def test_python_fallback(mode):
    assert (
        WorkerAllocator()
        .allocate(
            mode=mode,
            is_native=False,
            task_count=100,
            available_cpus=64,
        )
        .workers
        == 1
    )


@pytest.mark.parametrize("tasks", [0, 1, 2, 3])
def test_workload_limit(tasks):
    result = WorkerAllocator().allocate(
        is_native=True,
        task_count=tasks,
        available_cpus=10,
    )
    assert result.workers == tasks


def test_default_memory_limit():
    result = WorkerAllocator().allocate(
        mode=ExecutionMode.MAX,
        is_native=True,
        task_count=1000,
        available_cpus=64,
    )
    assert result.workers == 32
    assert result.payload_budget == 32 * 1024**2


def test_custom_memory_limit():
    result = WorkerAllocator().allocate(
        is_native=True,
        task_count=100,
        available_cpus=10,
        chunk_size=512 * 1024,
        memory_budget=4 * 1024**2,
    )
    assert result.workers == 2
    assert result.payload_budget == 4 * 1024**2


@pytest.mark.parametrize(
    "override",
    [
        {"mode": "auto"},
        {"is_native": 1},
        {"task_count": -1},
        {"task_count": True},
        {"chunk_size": 0},
        {"chunk_size": 1.5},
        {"memory_budget": 0},
        {"memory_budget": 1},
        {"available_cpus": 0},
        {"available_cpus": True},
    ],
)
def test_invalid_arguments(override):
    args = {"is_native": True, "task_count": 100, "available_cpus": 10}
    args.update(override)
    with pytest.raises(ValueError):
        WorkerAllocator().allocate(**args)


def test_process_cpu_count(monkeypatch):
    monkeypatch.setattr(os, "process_cpu_count", lambda: 6, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    assert WorkerAllocator.available_cpus() == 6


@pytest.mark.parametrize("missing", [True, False])
def test_cpu_count_fallback(monkeypatch, missing):
    if missing:
        monkeypatch.delattr(os, "process_cpu_count", raising=False)
    else:
        monkeypatch.setattr(os, "process_cpu_count", lambda: None, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    assert WorkerAllocator.available_cpus() == 8


def test_unknown_cpu_count(monkeypatch):
    monkeypatch.setattr(os, "process_cpu_count", lambda: None, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert WorkerAllocator.available_cpus() == 1
