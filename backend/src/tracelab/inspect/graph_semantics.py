"""Variable roles on a logical adjacency-list graph (formerly computed in the browser).

While a program walks an adjacency list, three kinds of locals matter:

* **vertex variables** hold a vertex index (``u``, the source being relaxed;
  ``v``, the neighbour);
* **metric variables** hold a weight/distance-like value (``w``, ``alt``);
* the **traversal pointer** is the local pointing at the chain node being read.

Roles are inferred from values and syntax only, never from names: an index into a
vertex-domain array is a vertex candidate; a value outside ``[-1, V]`` or equal to
∞ is a metric; a local equal to one of the active chain node's scalar payloads
binds to that edge. Roles are sticky for the session so a variable that once
proved to be a metric is not later mistaken for a vertex index.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from tracelab.contracts.snapshot import ArraySnapshot, Scalar
from tracelab.gdb.mi_values import INFINITY_SYMBOL


@dataclass(slots=True)
class DiscoveredEdge:
    u: int
    v: int
    label: str
    """Real struct field text: ``weight: 4`` (second scalar field) or a pointer field name."""
    metric_values: list[float] = field(default_factory=list)
    traversal_ptrs: list[str] = field(default_factory=list)

    @property
    def is_active(self) -> bool:
        return bool(self.traversal_ptrs)


@dataclass(frozen=True, slots=True)
class EdgeRoles:
    vertex_pointers: dict[int, list[str]]
    active_edge: tuple[int, int] | None
    metric_label: str | None
    """``var = value`` bound to the active edge, if a local mirrors its payload."""


def vertex_domain_arrays(arrays: Sequence[ArraySnapshot], vertex_count: int) -> list[ArraySnapshot]:
    return [
        a
        for a in arrays
        if not a.is_compound and a.kind != "matrix" and len(a.elements) == vertex_count
    ]


def _numeric(value: Scalar) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(value)
    except ValueError:
        return None


class VariableRoles:
    def __init__(self) -> None:
        self.metric_vars: set[str] = set()
        self.vertex_vars: set[str] = set()

    def assign(
        self,
        discovered: Sequence[DiscoveredEdge],
        locals_: Mapping[str, Scalar],
        arrays: Sequence[ArraySnapshot],
        vertex_count: int,
    ) -> EdgeRoles:
        scalars: dict[str, float] = {}
        for name, raw in locals_.items():
            text = str(raw).strip()
            if text in {INFINITY_SYMBOL, f"-{INFINITY_SYMBOL}"}:
                self.metric_vars.add(name)
                continue
            if text.lower().startswith("0x"):
                continue
            number = _numeric(raw)
            if number is None:
                continue
            scalars[name] = number
            if number > vertex_count or number < -1:
                self.metric_vars.add(name)

        candidates: dict[str, int] = {}
        for arr in vertex_domain_arrays(arrays, vertex_count):
            for name, idx in arr.active_indices.items():
                if 0 <= idx < vertex_count and name not in self.metric_vars:
                    candidates.setdefault(name, idx)

        pointers: dict[int, list[str]] = {}
        active = next((d for d in discovered if d.is_active), None)
        if active is None:
            for name, idx in candidates.items():
                if name not in self.metric_vars:
                    pointers.setdefault(idx, [])
                    if name not in pointers[idx]:
                        pointers[idx].append(name)
            return EdgeRoles(pointers, None, None)

        u_var = self._pick_source(candidates, active.u)
        if u_var is not None:
            self.vertex_vars.add(u_var)
            pointers[active.u] = [u_var]
        v_var = self._pick_target(candidates, active.v, u_var)
        if v_var is not None:
            self.vertex_vars.add(v_var)
            bucket = pointers.setdefault(active.v, [])
            if v_var not in bucket:
                bucket.append(v_var)

        bound: tuple[str, float] | None = None
        for name, value in scalars.items():
            if name in {u_var, v_var} or value not in active.metric_values:
                continue
            self.metric_vars.add(name)
            if name not in self.vertex_vars:
                bound = (name, value)

        for ptr in active.traversal_ptrs:
            tag = f"{ptr}→"
            bucket = pointers.setdefault(active.v, [])
            if tag not in bucket:
                bucket.append(tag)

        label = None
        if bound is not None:
            name, value = bound
            shown = int(value) if value.is_integer() else value
            label = f"{name} = {shown}"
        return EdgeRoles(pointers, (active.u, active.v), label)

    def _pick_source(self, candidates: Mapping[str, int], u: int) -> str | None:
        chosen: str | None = None
        for name, idx in candidates.items():
            if idx != u or name in self.metric_vars:
                continue
            if chosen is None or (name in self.vertex_vars and chosen not in self.vertex_vars):
                chosen = name
        return chosen

    def _pick_target(self, candidates: Mapping[str, int], v: int, u_var: str | None) -> str | None:
        chosen: str | None = None
        for name, idx in candidates.items():
            if idx != v or name == u_var or name in self.metric_vars:
                continue
            if chosen is None:
                chosen = name
            elif name in self.vertex_vars and chosen not in self.vertex_vars:
                self.metric_vars.add(chosen)
                chosen = name
            else:
                self.metric_vars.add(name)
        return chosen
