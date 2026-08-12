"""In-process fair scheduler for document extraction (spec sections 6 & 8).

Why not just fire every document off as its own FastAPI BackgroundTask? Because
BackgroundTasks admit work in the order requests happen to create it — if user A submits a
10-file batch and user B submits 1 file two seconds later, naive per-doc tasks would let all
of A's docs claim the concurrency budget first, and B's single file would sit behind all of
them. That violates "one user's batch cannot starve another's upload" (spec section 8).

Instead, each session gets its own FIFO queue, and a single dispatcher loop round-robins
across sessions — each pass gives every session with pending work a chance to start one
document, bounded by a global concurrency cap and a per-session cap. Still pure asyncio, no
Celery/Redis, appropriate for 2-3 concurrent users per spec section 9.
"""
import asyncio
import logging
from collections import defaultdict, deque

from backend.services.pipeline import process_document

logger = logging.getLogger("grn.queue_manager")


class FairQueueManager:
    def __init__(self, max_concurrent: int, max_concurrent_per_session: int):
        self._queues: dict[str, deque[str]] = defaultdict(deque)
        self._session_order: list[str] = []
        self._rr_index = 0
        self._in_flight_per_session: dict[str, int] = defaultdict(int)
        self._global_in_flight = 0
        self._max_concurrent = max_concurrent
        self._max_per_session = max_concurrent_per_session
        self._wakeup = asyncio.Event()
        self._dispatcher_task: asyncio.Task | None = None
        self._stopped = False

    def submit(self, session_id: str, document_id: str) -> None:
        if session_id not in self._queues:
            self._session_order.append(session_id)
        self._queues[session_id].append(document_id)
        self._wakeup.set()

    def start(self) -> None:
        self._stopped = False
        self._dispatcher_task = asyncio.create_task(self._dispatch_loop())

    async def stop(self) -> None:
        self._stopped = True
        self._wakeup.set()
        if self._dispatcher_task:
            await self._dispatcher_task

    async def _dispatch_loop(self) -> None:
        while not self._stopped:
            dispatched = self._dispatch_ready()
            if not dispatched:
                self._wakeup.clear()
                try:
                    # Timeout as a safety net (not the primary trigger) in case a wakeup is
                    # ever missed — keeps the dispatcher self-healing.
                    await asyncio.wait_for(self._wakeup.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass

    def _dispatch_ready(self) -> bool:
        """One round-robin pass: each session with pending work gets at most one document
        dispatched, so a large batch is interleaved fairly with everyone else's."""
        if not self._session_order:
            return False

        dispatched_any = False
        n = len(self._session_order)
        for _ in range(n):
            if self._global_in_flight >= self._max_concurrent:
                break
            idx = self._rr_index % n
            self._rr_index = (idx + 1) % n
            session_id = self._session_order[idx]
            queue = self._queues[session_id]

            if not queue or self._in_flight_per_session[session_id] >= self._max_per_session:
                continue

            document_id = queue.popleft()
            self._in_flight_per_session[session_id] += 1
            self._global_in_flight += 1
            asyncio.create_task(self._run(session_id, document_id))
            dispatched_any = True

        return dispatched_any

    async def _run(self, session_id: str, document_id: str) -> None:
        try:
            await process_document(document_id)
        except Exception:  # noqa: BLE001 — a bug in one document's processing must not wedge the dispatcher
            logger.exception("Unhandled error processing document %s", document_id)
        finally:
            self._in_flight_per_session[session_id] -= 1
            self._global_in_flight -= 1
            self._wakeup.set()


_manager: FairQueueManager | None = None


def init_queue_manager(max_concurrent: int, max_concurrent_per_session: int) -> FairQueueManager:
    global _manager
    _manager = FairQueueManager(max_concurrent, max_concurrent_per_session)
    _manager.start()
    return _manager


async def shutdown_queue_manager() -> None:
    if _manager:
        await _manager.stop()


def get_queue_manager() -> FairQueueManager:
    if _manager is None:
        raise RuntimeError("Queue manager not initialized — call init_queue_manager at app startup")
    return _manager
