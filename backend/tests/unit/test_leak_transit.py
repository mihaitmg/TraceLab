"""A value returned by a callee and still in flight is reachability evidence (E1)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.frames import FrameSnapshot
from tracelab.heap.reachability import BlockIndex, Extent
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors
from tracelab.inspect.leak_evidence import (
    TRANSIT_TYPE,
    Evidence,
    StopEvidence,
    collect_evidence,
)
from tracelab.inspect.snapshot_builder import build_inspectors

SOURCE = "int main(void) { return 0; }\n"
BLOCK = 0x4052A0


class NoEvaluator:
    def evaluate(self, expr: str) -> str | None:
        return None

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        return dict.fromkeys(exprs)

    def evaluate_int(self, expr: str) -> int | None:
        return None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        return dict.fromkeys(ranges)


def _inspectors() -> Inspectors:
    source = CSourceIndex(SOURCE)
    ins = build_inspectors(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        NoEvaluator(),
        TypeResolver(lambda _: ""),
    )
    site = AllocationSite(line=1, function="new_node", size=16, step=1)
    ins.heap.record_allocation(hex(BLOCK), 16, site)
    return ins


def _evidence(transit: tuple[str, str] | None) -> Evidence:
    frame = FrameSnapshot(call_stack=("main", "insert"), variables=())
    stop = StopEvidence(frame, ClassifiedFrame(), [], None, transit)
    return collect_evidence(stop, _inspectors(), BlockIndex([Extent(BLOCK, 16)]), {})


def test_pointer_in_flight_is_a_root_labelled_by_its_callee() -> None:
    evidence = _evidence(("new_node", f"(AVLNode *) {hex(BLOCK)}"))
    assert evidence.roots[BLOCK] == "new_node()"
    assert (BLOCK, TRANSIT_TYPE) in evidence.typed
    assert not evidence.hidden_stack_pointer


def test_struct_in_flight_hides_pointers() -> None:
    evidence = _evidence(("make_pair", "{a = 0x4052a0, b = 0x4052c0}"))
    assert evidence.roots == {}
    assert evidence.hidden_stack_pointer


def test_no_value_in_flight_adds_nothing() -> None:
    evidence = _evidence(None)
    assert evidence.roots == {}
    assert not evidence.hidden_stack_pointer
