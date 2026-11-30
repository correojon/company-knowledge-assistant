"""Queued processing jobs wait on one dedicated worker, never in the request
threadpool (code review: a large batch of uploads must not starve the API)."""

import asyncio
import threading
from typing import Any

import anyio.to_thread
import pytest

from app.documents import service


async def test_queued_jobs_hold_no_request_threads_and_run_one_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    running = 0
    most_at_once = 0

    def fake_process(*_args: Any) -> None:
        nonlocal running, most_at_once
        with lock:
            running += 1
            most_at_once = max(most_at_once, running)
        started.set()
        release.wait(5)
        with lock:
            running -= 1

    monkeypatch.setattr(service, "process_document", fake_process)
    limiter = anyio.to_thread.current_default_thread_limiter()
    limiter.total_tokens = 2  # far fewer request threads than queued jobs

    jobs = [
        asyncio.create_task(service.run_processing(None, None, n, 0))  # type: ignore[arg-type]
        for n in range(6)
    ]
    try:
        while not started.is_set():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

        assert limiter.borrowed_tokens == 0
        # A sync route still gets a thread while six jobs are queued.
        answer = await asyncio.wait_for(anyio.to_thread.run_sync(lambda: "ok"), 2)
        assert answer == "ok"
    finally:
        release.set()
        await asyncio.wait_for(asyncio.gather(*jobs), 10)

    assert most_at_once == 1
