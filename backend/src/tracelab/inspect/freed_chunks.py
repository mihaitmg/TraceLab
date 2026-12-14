"""Was a block the ledger holds as live freed out of sight? (glibc tcache metadata)

The text of the members settles most blocks (:mod:`tracelab.heap.tcache`). A number in the
first member proves nothing on its own: without PIE the heap starts at page ``0x405`` or so,
and a counter passes through 1029. Only then is the head of the chunk read raw, and the
members in its second word must have changed since the block was last seen live, as the key
``free`` writes there changes them.
"""

from __future__ import annotations

from collections.abc import Mapping

from tracelab.dwarf.alignment import pointee_alignment
from tracelab.heap.lifecycle import HeapBlock
from tracelab.heap.tcache import (
    FREE_LIST_ENTRY_BYTES,
    KEY_OFFSET,
    holds_free_list_entry,
    looks_tcache_poisoned,
)
from tracelab.inspect.context import Inspectors


def shows_free_list_metadata(
    ins: Inspectors, block: HeapBlock, struct_type: str, raw_fields: Mapping[str, str]
) -> bool:
    """The members read at ``block`` are what glibc leaves in a freed chunk."""

    def confirm() -> bool:
        previous = block.last_members
        if previous is not None and not _second_word_changed(
            ins, struct_type, previous, raw_fields
        ):
            return False
        head = (int(block.address, 16), FREE_LIST_ENTRY_BYTES)
        data = ins.evaluator.read_memory_many([head])[head]
        return holds_free_list_entry(block.address, data, ins.heap.is_known)

    return looks_tcache_poisoned(
        block.address,
        raw_fields,
        ins.types.struct_fields(struct_type),
        ins.heap.is_known,
        alignment_of=lambda decl: pointee_alignment(ins.types, decl),
        confirm=confirm,
    )


def _second_word_changed(
    ins: Inspectors, struct_type: str, before: Mapping[str, str], now: Mapping[str, str]
) -> bool:
    """A member stored in the key's word reads differently (``True`` too when none is)."""
    names = list(now)
    layout = ins.types.struct_offsets(struct_type)
    if layout is None or len(layout[0]) != len(names):
        inside = names[1:]
    else:
        offsets, size = layout
        ends = [*offsets[1:], size]
        inside = [
            name
            for name, start, end in zip(names, offsets, ends, strict=True)
            # A bit-field has no offset of its own: it may sit there.
            if (start is None or start < FREE_LIST_ENTRY_BYTES)
            and (end is None or end > KEY_OFFSET)
        ]
    return not inside or any(before.get(name) != now[name] for name in inside)
