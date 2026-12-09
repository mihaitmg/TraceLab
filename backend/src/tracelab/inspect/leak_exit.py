"""End-of-trace heap views: the exit report and the leaked cards, both pure.

The exit report categorises the tracked blocks alive when ``main`` returned the way
Memcheck does: reached from a global through start pointers (still reachable), only
through an interior pointer (possibly lost), or not at all (lost, together with every
block the live pass already reported leaked). Leaked cards are replayed from the
ledger without reading memory.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from itertools import chain, repeat

from tracelab.contracts.snapshot import (
    ExitBlock,
    ExitBlockState,
    GraphEdge,
    GraphNode,
    HeapExitReport,
)
from tracelab.heap.lifecycle import UNKNOWN_BLOCK_TYPE, HeapBlock, HeapLedger
from tracelab.heap.reachability import BlockIndex, Extent, reach
from tracelab.inspect.crawl_state import DecodedBlock
from tracelab.inspect.leak_evidence import (
    ContainerZone,
    address_of,
    unreadable_container_reached,
    untracked_containers,
)


def categorise_exit(
    heap: HeapLedger,
    live: Mapping[int, HeapBlock],
    index: BlockIndex,
    *,
    zone: ContainerZone,
    globals_words: Sequence[int],
    contents: Mapping[int, Sequence[int]],
    opaque: Collection[int],
    field_suspects: Mapping[int, Sequence[int]],
    decoded: Mapping[int, DecodedBlock],
) -> HeapExitReport | None:
    """The exit report from the globals' words and every tracked block's known words.

    Completely decoded untracked blocks are followed too (start pointers only, their
    extent is unknown). ``None`` when a block that is not still reachable might be
    held through a container whose words nobody could read.
    """
    containers = untracked_containers(heap, index, decoded)
    merged: dict[int, Sequence[int]] = {start: contents.get(start, ()) for start in live}
    merged.update(containers)
    through = BlockIndex(
        [
            *(Extent(start, block.size or 0) for start, block in live.items()),
            *map(Extent, containers, repeat(0)),
        ]
    )
    result = reach(through, globals_words, merged)
    if not live.keys() <= result.start_reached:
        reached_words = [merged[start] for start in result.reached]
        opaque_words = [merged[start] for start in result.reached if start in opaque]
        field_words = [field_suspects.get(start, ()) for start in result.reached]
        if unreadable_container_reached(
            decoded,
            heap,
            index,
            zone,
            seen=set(globals_words).union(*reached_words),
            suspects=chain(globals_words, *opaque_words, *field_words),
        ):
            return None

    def state_of(start: int) -> ExitBlockState:
        if start in result.start_reached:
            return "still_reachable"
        return "possibly_lost" if start in result.reached else "lost"

    states = [(block, state_of(start)) for start, block in live.items()]
    return exit_report_of(states, heap)


def exit_report_of(
    states: Sequence[tuple[HeapBlock, ExitBlockState]], heap: HeapLedger
) -> HeapExitReport:
    """The report of the categorised live ``states``; every leaked block counts as lost."""
    lost: list[tuple[HeapBlock, ExitBlockState]] = [(b, "lost") for b in heap.leaked_blocks()]
    blocks = [
        ExitBlock(address=b.address, size=b.size, allocation=b.allocation, state=state)
        for b, state in sorted([*states, *lost], key=lambda item: address_of(item[0].address) or 0)
        if b.size is not None and b.allocation is not None
    ]

    def total(state: ExitBlockState) -> tuple[int, int]:
        sizes = [b.size for b in blocks if b.state == state]
        return sum(sizes), len(sizes)

    (kept, kept_n), (maybe, maybe_n) = total("still_reachable"), total("possibly_lost")
    gone, gone_n = total("lost")
    return HeapExitReport(
        still_reachable_bytes=kept,
        still_reachable_blocks=kept_n,
        possibly_lost_bytes=maybe,
        possibly_lost_blocks=maybe_n,
        lost_bytes=gone,
        lost_blocks=gone_n,
        blocks=blocks,
    )


def leaked_cards(heap: HeapLedger, cap: int) -> tuple[list[GraphNode], list[GraphEdge]]:
    """Cards of the newest ``cap`` typed leaked blocks and the edges among them."""
    typed = [b for b in heap.leaked_blocks() if b.type and b.type != UNKNOWN_BLOCK_TYPE]
    typed.sort(key=lambda b: b.leak.step if b.leak is not None else 0, reverse=True)
    shown = typed[:cap]
    ids = {b.address for b in shown}
    nodes = [
        GraphNode(
            id=b.address,
            type=b.type,
            c_type=b.type,
            label=b.label or b.type.removeprefix("struct "),
            status="leaked",
            fields=dict(b.fields),
            is_active=False,
            self_ref_order=list(b.self_ref_order),
            allocation=b.allocation,
            leak=b.leak,
        )
        for b in shown
    ]
    edges = [e.model_copy() for b in shown for e in b.edges if e.target in ids]
    return nodes, edges
