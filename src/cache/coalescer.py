import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class RequestCoalescer:
    "Singleflight coalescer collapsing concurrent identical requests into one upstream call."

    def __init__(self) -> None:
        self._in_flight: dict[str, asyncio.Task[object]] = {}

    async def execute(self, key: str, fn: Callable[[], Awaitable[T]]) -> tuple[T, bool]:
        "Returns (result, was_coalesced). Uses asyncio.shield so client disconnect won't kill peers."
        existing = self._in_flight.get(key)
        if existing is not None:
            res = await asyncio.shield(existing)
            return res, True  # type: ignore[return-value]

        task: asyncio.Task[object] = asyncio.create_task(fn())  # type: ignore[arg-type]
        self._in_flight[key] = task
        try:
            res = await asyncio.shield(task)
            return res, False  # type: ignore[return-value]
        finally:
            if self._in_flight.get(key) is task:
                self._in_flight.pop(key, None)
