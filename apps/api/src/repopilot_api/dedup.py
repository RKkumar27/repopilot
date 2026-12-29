from threading import Lock
from typing import Protocol, runtime_checkable


@runtime_checkable
class DeliveryStore(Protocol):
    def is_duplicate(self, delivery_id: str) -> bool:
        """Return True if the delivery ID has already been processed."""
        ...

    def mark_seen(self, delivery_id: str) -> None:
        """Record the delivery ID as processed."""
        ...


class InMemoryDeliveryStore:
    """Thread-safe bounded FIFO delivery store for webhook deduplication."""

    def __init__(self, max_size: int = 10_000) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be positive")
        self._max_size = max_size
        self._seen: dict[str, None] = {}
        self._lock = Lock()

    def is_duplicate(self, delivery_id: str) -> bool:
        with self._lock:
            return delivery_id in self._seen

    def mark_seen(self, delivery_id: str) -> None:
        with self._lock:
            if delivery_id in self._seen:
                return
            if len(self._seen) >= self._max_size:
                oldest_key = next(iter(self._seen))
                del self._seen[oldest_key]
            self._seen[delivery_id] = None
