from __future__ import annotations

from tracelab.contracts.snapshot import ArraySnapshot, Scalar
from tracelab.inspect.graph_semantics import DiscoveredEdge, VariableRoles


def _dist(active: dict[str, int]) -> ArraySnapshot:
    return ArraySnapshot(name="dist", type="int", elements=[0, 4, 1, "∞"], active_indices=active)


def test_active_edge_binds_vertex_and_metric_roles() -> None:
    roles = VariableRoles()
    edges = [
        DiscoveredEdge(2, 1, "weight: 2", [2.0], ["e"]),
        DiscoveredEdge(0, 1, "weight: 4", [4.0], []),
    ]
    locals_: dict[str, Scalar] = {"u": 2, "v": 1, "w": 2, "best": "∞", "e": "0x4052a0"}
    result = roles.assign(edges, locals_, [_dist({"u": 2, "v": 1})], vertex_count=4)
    assert result.active_edge == (2, 1)
    assert result.vertex_pointers[2] == ["u"]
    assert result.vertex_pointers[1] == ["v", "e→"]
    assert result.metric_label == "w = 2"
    assert {"w", "best"} <= roles.metric_vars
    assert {"u", "v"} <= roles.vertex_vars


def test_without_active_edge_every_vertex_candidate_is_shown() -> None:
    roles = VariableRoles()
    roles.metric_vars.add("k")
    result = roles.assign([], {"u": 0}, [_dist({"u": 0, "k": 3})], vertex_count=4)
    assert result.active_edge is None
    assert result.metric_label is None
    assert result.vertex_pointers == {0: ["u"]}


def test_out_of_domain_values_become_metrics() -> None:
    roles = VariableRoles()
    roles.assign([], {"total": 99, "neg": -5, "i": 2}, [], vertex_count=4)
    assert roles.metric_vars == {"total", "neg"}
