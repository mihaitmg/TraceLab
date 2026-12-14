import json

import pytest
from pydantic import TypeAdapter, ValidationError

from tracelab.contracts.audit import AuditResponse, LeakSummary, ValgrindDiagnostic
from tracelab.contracts.protocol import (
    MAX_SOURCE_BYTES,
    ProfileRequest,
    RecordingWindow,
    TraceStartRequest,
    WindowBound,
)
from tracelab.contracts.schema import build_contract_schema
from tracelab.contracts.snapshot import (
    AllocationSite,
    ArraySnapshot,
    CompletedEvent,
    CompoundElement,
    ExecutionSnapshot,
    GraphEdge,
    GraphNode,
    HeapStats,
    MemoryWarning,
    TraceEvent,
    WindowOpening,
    WindowOutcome,
)


def test_snapshot_defaults_and_core_field_names() -> None:
    snap = ExecutionSnapshot(step=1, line=10, source_file="target.c", call_stack=["main"])
    dumped = snap.model_dump()
    for key in (
        "step",
        "line",
        "source_file",
        "call_stack",
        "arrays",
        "graph",
        "logical_graph",
        "stack_frames",
        "status",
    ):
        assert key in dumped
    assert dumped["event"] == "snapshot"
    assert dumped["schema_version"] == 6
    assert dumped["graph"] == {"nodes": [], "edges": [], "logical_graph": None}


def test_array_elements_accept_scalars_and_compounds() -> None:
    arr = ArraySnapshot(
        name="items",
        type="struct item",
        is_compound=True,
        elements=[
            3,
            "∞",
            CompoundElement(fields={"id": 1, "w": 2.5}, label="id: 1", value=2.5, secondary="id=1"),
        ],
        active_indices={"i": 0},
    )
    round_tripped = ArraySnapshot.model_validate_json(arr.model_dump_json())
    assert round_tripped == arr
    assert isinstance(round_tripped.elements[2], CompoundElement)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        GraphEdge.model_validate({"source": "a", "target": "b", "label": "next", "w": 1})


def test_trace_event_union_discriminates_by_event() -> None:
    adapter: TypeAdapter[TraceEvent] = TypeAdapter(TraceEvent)
    evt = adapter.validate_python({"event": "completed", "total_steps": 7})
    assert isinstance(evt, CompletedEvent)


def test_trace_request_defaults_and_limits() -> None:
    req = TraceStartRequest.model_validate({"code": "int main(void){return 0;}"})
    assert req.trace_mode == "into"
    with pytest.raises(ValidationError):
        TraceStartRequest.model_validate({"code": "x", "trace_mode": "sideways"})
    with pytest.raises(ValidationError):
        TraceStartRequest.model_validate({"code": "x" * (MAX_SOURCE_BYTES + 1)})


def test_profile_request_defaults_and_limits() -> None:
    req = ProfileRequest.model_validate({"code": "int main(void){return 0;}"})
    assert (req.simulate_cache, req.stdin) == (False, None)
    assert ProfileRequest.model_validate({"code": "x", "simulate_cache": True}).simulate_cache
    with pytest.raises(ValidationError):
        ProfileRequest.model_validate({"code": "x" * (MAX_SOURCE_BYTES + 1)})
    with pytest.raises(ValidationError):
        ProfileRequest.model_validate({"code": "x", "simulate_cache": "yes"})


def test_audit_helpers() -> None:
    leaks = LeakSummary(definitely_lost_bytes=8, still_reachable_bytes=4)
    assert leaks.total_leaked_bytes == 12
    diag = ValgrindDiagnostic(id="1", kind="Leak_DefinitelyLost", what="8 bytes lost")
    assert diag.is_leak
    resp = AuditResponse(status="completed", errors=[diag])
    assert "is_leak" not in resp.model_dump()["errors"][0]


def test_schema_version_is_6() -> None:
    snap = ExecutionSnapshot(step=1, line=10, source_file="target.c", call_stack=["main"])
    assert snap.model_dump()["schema_version"] == 6


def test_snapshot_heap_defaults_to_null() -> None:
    snap = ExecutionSnapshot(step=1, line=10, source_file="target.c", call_stack=["main"])
    assert snap.model_dump()["heap"] is None


def test_leak_warning_serializes_without_access() -> None:
    warning = MemoryWarning(
        kind="leak",
        line=30,
        function="main",
        expression="chain",
        pointer="chain",
        address="0x4052a0",
        allocation=AllocationSite(line=13, function="make_link", size=16, step=5),
        leak_kind="definite",
    )
    dumped = warning.model_dump()
    assert dumped["access"] is None
    assert dumped["leak_kind"] == "definite"
    assert dumped["last_reachable_step"] is None
    assert dumped["allocation"] == {"line": 13, "function": "make_link", "size": 16, "step": 5}


def test_graph_node_accepts_leaked_status() -> None:
    node = GraphNode(id="0x1", type="node", label="n", status="leaked", fields={}, is_active=False)
    dumped = node.model_dump()
    assert dumped["status"] == "leaked"
    assert dumped["allocation"] is None
    assert dumped["leak"] is None


def test_completed_heap_exit_defaults_none() -> None:
    assert CompletedEvent(total_steps=3).model_dump()["heap_exit"] is None


def test_diagnostic_aux_replaces_auxwhat() -> None:
    assert "auxwhat" not in ValgrindDiagnostic.model_fields
    assert ValgrindDiagnostic(id="1", kind="InvalidRead", what="w").aux == []


def test_schema_export_includes_heap_models() -> None:
    defs = build_contract_schema()["$defs"]
    for name in ("HeapStats", "HeapExitReport", "HeapSiteCost", "ValgrindAux"):
        assert name in defs


# --------------------------------------------------------------------- v6 windows
def test_a_recording_window_needs_a_bound() -> None:
    with pytest.raises(ValidationError, match="a recording window needs a start or a stop"):
        RecordingWindow()
    assert RecordingWindow(stop=WindowBound(line=4)).start is None


def test_window_bounds_are_positive_lines_and_hits() -> None:
    with pytest.raises(ValidationError):
        WindowBound(line=0)
    with pytest.raises(ValidationError):
        WindowBound(line=3, hit=0)
    with pytest.raises(ValidationError):
        WindowBound(line=3, hit=1_000_001)
    assert WindowBound(line=3).hit == 1


def test_trace_requests_carry_an_optional_window() -> None:
    assert TraceStartRequest(code="x").window is None
    request = TraceStartRequest.model_validate(
        {"code": "x", "window": {"start": {"line": 12, "hit": 5}}}
    )
    assert request.window == RecordingWindow(start=WindowBound(line=12, hit=5))


def test_snapshots_and_completions_default_to_no_window() -> None:
    snap = ExecutionSnapshot(step=1, line=10, source_file="target.c", call_stack=["main"])
    assert snap.model_dump()["window"] is None
    assert CompletedEvent(total_steps=0).model_dump()["window"] is None
    opened = snap.model_copy(update={"window": WindowOpening(start_line=10, hit=2)})
    assert opened.model_dump()["window"] == {"start_line": 10, "hit": 2}
    outcome = WindowOutcome(
        start_reached=False, stop_reached=False, stop_line=None, tail_fast_forwarded=False
    )
    assert CompletedEvent(total_steps=0, window=outcome).model_dump()["window"] == {
        "start_reached": False,
        "stop_reached": False,
        "stop_line": None,
        "tail_fast_forwarded": False,
    }


def test_heap_stats_count_blocks_lost_before_the_window() -> None:
    stats = HeapStats()
    assert (stats.lost_before_window_bytes, stats.lost_before_window_blocks) == (0, 0)


def test_the_schema_export_lists_the_window_models() -> None:
    defs = build_contract_schema()["$defs"]
    for name in ("WindowOpening", "WindowOutcome", "RecordingWindow", "WindowBound"):
        assert name in defs


def test_non_finite_floats_are_never_sent_as_null() -> None:
    """JSON has no infinity, and ``null`` is not a ``Scalar``."""
    inf, nan = float("inf"), float("nan")
    cell = CompoundElement(fields={"w": -inf}, label="w", value=nan, secondary="")
    array = ArraySnapshot(name="a", type="double", elements=[inf, 1.5, cell], rows=[[nan]])
    wire = json.loads(array.model_dump_json())
    assert wire["elements"][:2] == ["Infinity", 1.5]
    assert wire["elements"][2]["fields"] == {"w": "-Infinity"}
    assert wire["elements"][2]["value"] == "NaN"
    assert wire["rows"] == [["NaN"]]
