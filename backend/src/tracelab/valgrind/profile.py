"""Reduce a Callgrind profile into the wire rows of a ``ProfileResponse`` (pure).

Self costs are summed per function and per user source line. Inclusive costs come from
the call edges, and recursion makes them easy to over-count: a recursive call's
inclusive cost already contains every deeper level. Callgrind names deeper recursion
levels ``fn'2`` (``--separate-recs``), so a call to the bare name ``fn`` is an
*outermost* activation, one that no other activation of ``fn`` encloses. Hence:

* a function's inclusive cost is the sum of the calls to its outermost activation
  (exact, also for mutual recursion such as ``a -> b -> a``); a function never entered
  through a recorded call (the dump was cut while it ran) falls back to its self cost
  plus the outermost calls it made;
* a line's inclusive cost is its self cost plus the calls it made to outermost
  activations of *other* functions, so recursive calls are never added again.

Every inclusive cost is then clamped to the program totals (and a line's to its
function's), so no percentage can exceed 100 %.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from tracelab.contracts.profile import (
    CacheGeometry,
    CacheLevel,
    FunctionCost,
    LineCost,
    ProfileCosts,
)
from tracelab.valgrind.callgrind import CallCost, CallgrindProfile, CostLine
from tracelab.valgrind.xml_parser import is_user_file

CACHE_GEOMETRY = CacheGeometry(
    levels=[
        CacheLevel(name="I1", size_bytes=32768, line_bytes=64, associativity=8),
        CacheLevel(name="D1", size_bytes=32768, line_bytes=64, associativity=8),
        CacheLevel(name="LL", size_bytes=8388608, line_bytes=64, associativity=16),
    ]
)
"""The fixed cache Callgrind simulates: never the host CPU's."""
MAX_PROFILE_FUNCTIONS = 64
EVENT_FIELDS = {
    "Ir": "ir",
    "Dr": "dr",
    "Dw": "dw",
    "I1mr": "i1mr",
    "D1mr": "d1mr",
    "D1mw": "d1mw",
    "ILmr": "ilmr",
    "DLmr": "dlmr",
    "DLmw": "dlmw",
}
_FIELDS = tuple(EVENT_FIELDS.values())
_LEVEL_SUFFIX_RE = re.compile(r"'\d+$")
_CACHE_DESC_RE = re.compile(r"^(I1|D1|LL) cache:\s+(\d+) B, (\d+) B, (\d+)-way associative$")

Vector = list[int]
_FnKey = tuple[str, bool]
"""A function's base name and whether it is user code."""


def parse_cache_geometry(descs: Iterable[str]) -> CacheGeometry | None:
    """The simulated geometry from Callgrind's ``desc:`` lines; ``None`` without all levels."""
    levels: dict[str, CacheLevel] = {}
    for desc in descs:
        match = _CACHE_DESC_RE.match(desc.strip())
        if match is not None:
            name, size, line, ways = match.groups()
            levels[name] = CacheLevel.model_validate(
                {
                    "name": name,
                    "size_bytes": int(size),
                    "line_bytes": int(line),
                    "associativity": int(ways),
                }
            )
    if set(levels) != {"I1", "D1", "LL"}:
        return None
    return CacheGeometry(levels=[levels["I1"], levels["D1"], levels["LL"]])


@dataclass(frozen=True, slots=True)
class ProfileReduction:
    complete: bool
    totals: ProfileCosts
    user_self: ProfileCosts
    functions: list[FunctionCost]
    functions_dropped: int
    lines: list[LineCost]


def _zero() -> Vector:
    return [0] * len(_FIELDS)


def _add(into: Vector, other: Sequence[int]) -> None:
    for i, value in enumerate(other):
        into[i] += value


def _clamp(value: Sequence[int], low: Sequence[int], high: Sequence[int]) -> Vector:
    return [min(max(v, lo), hi) for v, lo, hi in zip(value, low, high, strict=True)]


def _costs(vector: Sequence[int]) -> ProfileCosts:
    return ProfileCosts(**dict(zip(_FIELDS, vector, strict=True)))


def _split_level(name: str) -> tuple[str, bool]:
    """``(base name, outermost)``: ``fib'2`` is ``("fib", False)``."""
    base = _LEVEL_SUFFIX_RE.sub("", name)
    return base, base == name


class _Totals:
    """Per-function and per-user-line sums over a whole profile.

    Only lines from 1 up get a row: Callgrind puts instructions without line info on
    line 0, and they still count toward the user's own cost (``user_self``).
    """

    def __init__(self, events: Sequence[str], source_name: str) -> None:
        self._slots = [
            (i, _FIELDS.index(EVENT_FIELDS[e])) for i, e in enumerate(events) if e in EVENT_FIELDS
        ]
        self._source = source_name
        self.fn_self: defaultdict[_FnKey, Vector] = defaultdict(_zero)
        self.fn_entered: defaultdict[_FnKey, Vector] = defaultdict(_zero)
        self.fn_children: defaultdict[_FnKey, Vector] = defaultdict(_zero)
        self.fn_calls: defaultdict[_FnKey, int] = defaultdict(int)
        self.user_self: Vector = _zero()
        self.line_self: defaultdict[int, Vector] = defaultdict(_zero)
        self.line_children: defaultdict[int, Vector] = defaultdict(_zero)
        self.line_calls: defaultdict[int, int] = defaultdict(int)
        self.line_owner: defaultdict[int, defaultdict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )

    def vector(self, costs: Sequence[int]) -> Vector:
        out = _zero()
        for src, dst in self._slots:
            if src < len(costs):
                out[dst] = costs[src]
        return out

    def is_user(self, file: str) -> bool:
        return is_user_file(file, self._source)

    def self_cost(self, cost: CostLine) -> None:
        line = cost.line
        vector, user = self.vector(cost.costs), self.is_user(cost.file)
        name, _ = _split_level(cost.function)
        _add(self.fn_self[(name, user)], vector)
        if user:
            _add(self.user_self, vector)
        if user and line > 0:
            _add(self.line_self[line], vector)
            # Weighted by Ir, plus one so a line costing nothing still names its owner.
            self.line_owner[line][name] += vector[0] + 1

    def call(self, call: CallCost) -> None:
        line = call.line
        vector, user = self.vector(call.costs), self.is_user(call.file)
        caller = (_split_level(call.function)[0], user)
        callee_name, outermost = _split_level(call.callee)
        target = (callee_name, self.is_user(call.callee_file))
        self.fn_calls[target] += call.count
        if outermost:
            _add(self.fn_entered[target], vector)
        nested = outermost and target != caller
        if nested:
            _add(self.fn_children[caller], vector)
        if user and line > 0:
            self.line_calls[line] += call.count
            self.line_owner[line].setdefault(caller[0], 0)
            if nested:
                _add(self.line_children[line], vector)


def _function_rows(
    acc: _Totals, totals: Vector, source_name: str
) -> tuple[list[FunctionCost], dict[str, Vector]]:
    rows: list[FunctionCost] = []
    inclusive_of: dict[str, Vector] = {}
    keys = set(acc.fn_self) | set(acc.fn_entered) | set(acc.fn_calls)
    for key in keys:
        name, user = key
        own = acc.fn_self.get(key, _zero())
        if key in acc.fn_entered:
            raw = acc.fn_entered[key]
        else:
            raw = [s + c for s, c in zip(own, acc.fn_children.get(key, _zero()), strict=True)]
        inclusive = _clamp(raw, own, totals)
        if not any(inclusive) and not user:
            continue
        if user:
            inclusive_of[name] = inclusive
        rows.append(
            FunctionCost(
                name=name,
                file=source_name if user else "",
                is_user=user,
                calls=acc.fn_calls.get(key, 0),
                self_cost=_costs(own),
                inclusive_cost=_costs(inclusive),
            )
        )
    return rows, inclusive_of


def _order(rows: Iterable[FunctionCost]) -> list[FunctionCost]:
    return sorted(rows, key=lambda f: (-f.inclusive_cost.ir, -f.self_cost.ir, f.name))


def reduce_profile(profile: CallgrindProfile, source_name: str) -> ProfileReduction:
    """Aggregate ``profile`` into function and user-line rows keyed by ``(file, line)``."""
    acc = _Totals(profile.events, source_name)
    for cost in profile.self_costs:
        acc.self_cost(cost)
    for call in profile.calls:
        acc.call(call)

    complete = profile.ended
    if profile.totals is not None:
        totals = acc.vector(profile.totals)
    else:
        totals = _zero()
        for own in acc.fn_self.values():
            _add(totals, own)

    rows, inclusive_of = _function_rows(acc, totals, source_name)
    user_rows = [f for f in rows if f.is_user]
    library = _order(f for f in rows if not f.is_user)
    room = max(0, MAX_PROFILE_FUNCTIONS - len(user_rows))
    functions = _order([*user_rows, *library[:room]])

    lines: list[LineCost] = []
    for line in sorted(set(acc.line_self) | set(acc.line_children) | set(acc.line_calls)):
        own = acc.line_self.get(line, _zero())
        owners = acc.line_owner[line]
        function = max(sorted(owners), key=lambda n: owners[n]) if owners else ""
        raw = [s + c for s, c in zip(own, acc.line_children.get(line, _zero()), strict=True)]
        ceiling = inclusive_of.get(function, totals)
        inclusive = _clamp(raw, own, [min(a, b) for a, b in zip(ceiling, totals, strict=True)])
        if not any(own) and not any(inclusive) and not acc.line_calls.get(line):
            continue
        lines.append(
            LineCost(
                file=source_name,
                line=line,
                function=function,
                calls=acc.line_calls.get(line, 0),
                self_cost=_costs(own),
                inclusive_cost=_costs(inclusive),
            )
        )

    return ProfileReduction(
        complete=complete,
        totals=_costs(totals),
        user_self=_costs(acc.user_self),
        functions=functions,
        functions_dropped=len(library) - min(room, len(library)),
        lines=lines,
    )
