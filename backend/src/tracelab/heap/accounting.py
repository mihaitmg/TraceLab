"""Running heap counters of the tracked blocks (the ledger owns one instance)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class HeapCounters:
    total_allocated_bytes: int = 0
    total_allocs: int = 0
    total_freed_bytes: int = 0
    total_frees: int = 0
    peak_bytes: int = 0
    """Highest live byte count observed; measured at stop granularity."""

    def on_alloc(self, size: int) -> None:
        self.total_allocs += 1
        self.total_allocated_bytes += size

    def on_free(self, size: int) -> None:
        self.total_frees += 1
        self.total_freed_bytes += size

    def observe_live(self, live_bytes: int) -> None:
        self.peak_bytes = max(self.peak_bytes, live_bytes)
