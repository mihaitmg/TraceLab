"""Struct values for one pointer crawl, field by field as GDB formats them.

With the in-GDB extension, the first read of a wave's seeds fetches their whole struct
closure in one ``-tracelab-crawl``; later waves are served from that closure and only
addresses it did not reach (another type, a table slot, a truncated walk) cost another
call. Without it, each wave dereferences its structs in one batched MI round trip.
Either way a block reads as ``{member: text}``, or ``{}`` when it cannot be read.
"""

from __future__ import annotations

from collections.abc import Sequence

from tracelab.gdb.extension import CrawlRoot
from tracelab.gdb.mi_values import parse_gdb_struct_body
from tracelab.heap.address_space import MIN_DATA_ADDRESS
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
        extension = self.ins.extension
        if extension is None:
            return self._read_mi(items)
        types = self.ins.types
        keys = {addr: (int(addr, 16), types.struct_name(stype)) for addr, stype, _ in items}
        missing = [
            CrawlRoot(keys[addr][0], keys[addr][1], owner)
            for addr, _, owner in items
            if keys[addr] not in self._closure
        ]
        if missing:
            self._fetch(extension, missing, max(room, len(missing)))
        return {addr: self._closure.get(key, {}) for addr, key in keys.items()}

    def _fetch(self, extension: StructCrawler, roots: list[CrawlRoot], max_nodes: int) -> None:
        released = {int(block.address, 16) for block in self.ins.heap.blocks() if block.is_released}
        reply = extension.crawl(
            roots, skip=released, max_nodes=max_nodes, low_guard=MIN_DATA_ADDRESS
        )
        for block in reply.blocks:
            key = (block.address, self.ins.types.struct_name(block.struct_type))
            if key not in self._closure:
                self._closure[key] = (
                    {field.name: field.text for field in block.fields} if block.readable else {}
                )

    def _read_mi(self, items: Sequence[WorkItem]) -> dict[str, Fields]:
        types = self.ins.types
        exprs = {addr: types.deref_expr(stype, addr) for addr, stype, _ in items}
        values = self.ins.evaluator.evaluate_many(exprs.values())
        out: dict[str, Fields] = {}
        for addr, expr in exprs.items():
            raw = values.get(expr)
            out[addr] = parse_gdb_struct_body(raw) if raw else {}
        return out
