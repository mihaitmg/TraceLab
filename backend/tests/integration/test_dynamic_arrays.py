"""Heap-allocated 1D arrays (``T *v = malloc(...)``) sized by the heap ledger."""

from __future__ import annotations

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import ArraySnapshot, ExecutionSnapshot

from .heap_trace import HeapTrace, heap_trace

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]

FIXTURE = "dynamic_1d_arrays.c"
HEAP_BUFFERS = {"product", "deref", "literal", "zeroed", "macro", "grown", "shrunk", "middle"}


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> HeapTrace:
    settings = Settings(
        workspace_root=tmp_path_factory.mktemp("dynamic") / "workspace",
        session_timeout_sec=30.0,
        step_inactivity_timeout_sec=3.0,
    )
    return heap_trace(FIXTURE, settings)


def arrays(snap: ExecutionSnapshot) -> dict[str, ArraySnapshot]:
    return {a.name: a for a in snap.arrays}


def stop_at(run: HeapTrace, text: str) -> ExecutionSnapshot:
    """The last stop on the only line containing ``text`` (before that line runs)."""
    line = run.line(text)
    stops = [s for s in run.snapshots if s.line == line]
    assert stops, f"no stop on line {line}"
    return stops[-1]


def test_every_allocation_spelling_is_drawn_with_its_proven_length(run: HeapTrace) -> None:
    seen = arrays(stop_at(run, 'printf("total'))
    expected: dict[str, list[int | float | str]] = {
        "product": [0, 2, 104, 6, 8],  # sizeof(int) * n
        "deref": [0.5, 1.5, 2.5, 3.5, 4.5],  # sizeof *deref * n
        "literal": [10, 11, 12],  # 3 * sizeof(long)
        "zeroed": [0, 0, 0, 9],  # calloc(4, sizeof(int))
        "macro": [k * k for k in range(10)],  # sizeof(short) * CAP
        "shrunk": [7, 8, 21],  # realloc(grown, sizeof *shrunk * 3)
        "middle": [104, 6, 8],  # product + 2: what is left of product's block
    }
    for name, values in expected.items():
        assert name in seen, f"{name} missing from {sorted(seen)}"
        assert seen[name].capacity == len(values), name
        assert seen[name].elements == values, name
        assert seen[name].kind != "matrix"


def test_realloc_growth_and_shrink_follow_the_block(run: HeapTrace) -> None:
    before_grow = arrays(stop_at(run, "int *grown = realloc"))
    assert before_grow["bare"].elements == [7, 8]

    grown = arrays(stop_at(run, "int *shrunk = realloc"))["grown"]
    assert grown.capacity == 6
    assert grown.elements == [7, 8, 20, 30, 40, 50]

    after = arrays(stop_at(run, "shrunk[2] += 1"))
    assert after["shrunk"].capacity == 3
    # The old pointers alias the shrunk block (realloc in place) or are released.
    for stale in ("bare", "grown"):
        assert stale not in after or after[stale].capacity == 3


def test_freed_buffers_leave_the_panel(run: HeapTrace) -> None:
    after_free = arrays(stop_at(run, "total -= 1"))
    assert "product" not in after_free
    assert "middle" not in after_free  # an interior pointer into the freed block
    assert "deref" in after_free

    final = arrays(stop_at(run, "return total"))
    assert not HEAP_BUFFERS & final.keys()


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("text", "a strdup string is never subscripted"),
        ("opaque", "void * has no element type"),
        ("tiny", "malloc(3) holds no whole int"),
        ("none", "NULL"),
        ("head", "a single struct node belongs to the graph"),
    ],
)
def test_non_buffers_never_reach_the_panel(run: HeapTrace, name: str, why: str) -> None:
    assert all(name not in arrays(s) for s in run.snapshots), why


def test_struct_nodes_stay_in_the_pointer_graph(run: HeapTrace) -> None:
    snap = stop_at(run, 'printf("total')
    live = [n for n in snap.graph.nodes if not n.is_freed]
    assert len(live) == 2
    assert all("Node" in n.type for n in live)
    assert sorted(int(n.fields["value"]) for n in live) == [1, 2]


def test_program_is_clean(run: HeapTrace) -> None:
    assert run.stdout.strip() == "total=241"
    assert run.warnings("oob_read") == []
    assert run.warnings("oob_write") == []
    assert run.leaks == []


# --------------------------------------------------------------------------- struct interiors
@pytest.fixture(scope="module")
def interior(tmp_path_factory: pytest.TempPathFactory) -> HeapTrace:
    settings = Settings(
        workspace_root=tmp_path_factory.mktemp("interior") / "workspace",
        session_timeout_sec=30.0,
        step_inactivity_timeout_sec=3.0,
    )
    return heap_trace("heap_struct_interior.c", settings)


@pytest.mark.parametrize("name", ["first", "second", "deep"])
def test_a_pointer_to_a_struct_member_is_not_sized_to_the_struct_end(
    interior: HeapTrace, name: str
) -> None:
    assert all(name not in arrays(s) for s in interior.snapshots)


def test_a_pointer_to_a_member_array_never_runs_past_it(interior: HeapTrace) -> None:
    sized = [a for s in interior.snapshots if (a := arrays(s).get("items")) is not None]
    assert all((a.capacity or 0) <= 4 for a in sized), [a.capacity for a in sized]


def test_interior_pointers_into_plain_buffers_still_work(interior: HeapTrace) -> None:
    seen = arrays(stop_at(interior, "printf("))
    assert seen["plain"].elements == [0, 1, 2, 3, 5, 5]
    assert seen["tail"].capacity == 2
    assert seen["tail"].elements == [5, 5]


def test_struct_interiors_keep_the_graph_and_output(interior: HeapTrace) -> None:
    snap = stop_at(interior, "printf(")
    assert sum(1 for n in snap.graph.nodes if not n.is_freed) == 3
    assert interior.stdout.split() == ["4", "5", "7", "30", "5"]
    assert interior.warnings("oob_read") == []
    assert interior.warnings("oob_write") == []
