"""Struct values for one pointer crawl, field by field as GDB formats them.

The first read of a wave's seeds fetches their whole struct closure inside GDB in one
``-tracelab-crawl``; later waves are served from that closure, and only addresses it
did not reach (another type, a table slot, a truncated walk) cost another call. A block
reads as ``{member: text}``, or ``{}`` when it cannot be read.
"""

from __future__ import annotations

from collections.abc import Sequence

from tracelab.gdb.extension import CrawlRoot
from tracelab.heap.address_space import MIN_DATA_ADDRESS
from tracelab.heap.lifecycle import BlockState
from tracelab.inspect.context import Inspectors, StructCrawler
from tracelab.inspect.crawl_state import WorkItem

Fields = dict[str, str]


class StructReads:
    """Reads for one crawl (one stop): memory may change before the next."""

    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._closure: dict[tuple[int, str], Fields] = {}

    def read(self, items: Sequence[WorkItem], room: int) -> dict[str, Fields]:
        """``{address: fields}`` for every ``(address, struct type, owner)`` in ``items``."""
        types = self.ins.types
        keys = {addr: (int(addr, 16), types.struct_name(stype)) for addr, stype, _ in items}
        missing = [CrawlRoot(*key) for key in keys.values() if key not in self._closure]
        if missing:
            self._fetch(self.ins.extension, missing, max(room, len(missing)))
        return {addr: self._closure.get(key, {}) for addr, key in keys.items()}

    def _fetch(self, extension: StructCrawler, roots: list[CrawlRoot], max_nodes: int) -> None:
        # Purged addresses stay out: there is one per block the program ever freed. GDB may
        # read through a stale pointer to one, but the crawler shows any released block from
        # the ledger and never uses those bytes.
        freed = {
            int(block.address, 16)
            for block in self.ins.heap.blocks()
            if block.state is BlockState.FREED
        }
        reply = extension.crawl(roots, skip=freed, max_nodes=max_nodes, low_guard=MIN_DATA_ADDRESS)
        for block in reply.blocks:
            key = (block.address, self.ins.types.struct_name(block.struct_type))
            if key not in self._closure:
                self._closure[key] = block.fields or {}
