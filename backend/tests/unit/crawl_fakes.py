"""A stand-in for the in-GDB ``-tracelab-crawl`` over a unit test's fake evaluator.

Each BFS level is answered by the evaluator's ``evaluate_many`` on the same
``*((struct T *)0x…)`` expressions GDB would print, so every fake evaluator that
scripts struct prints keeps working; struct-pointer members are followed through the
test's :class:`TypeResolver`, as the extension follows them through DWARF.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.dwarf.type_resolver import TypeKind, TypeResolver
from tracelab.gdb.extension import CrawlReply, CrawlRoot, RawBlock
from tracelab.gdb.mi_values import parse_gdb_struct_body
from tracelab.heap.address_space import extract_hex_address
from tracelab.inspect.context import Evaluator, Inspectors
from tracelab.inspect.snapshot_builder import build_inspectors


class EvaluatorCrawler:
    def __init__(self, evaluator: Evaluator, types: TypeResolver) -> None:
        self.evaluator = evaluator
        self.types = types
        self.calls: list[list[int]] = []
        """The root addresses of every crawl, in order."""
        self.skips: list[set[int]] = []
        """The addresses every crawl was told not to read, in order."""

    def crawl(
        self,
        roots: Sequence[CrawlRoot],
        *,
        skip: Collection[int],
        max_nodes: int,
        low_guard: int,
    ) -> CrawlReply:
        self.calls.append([root.address for root in roots])
        self.skips.append(set(skip))
        level = [(r.address, r.struct_type) for r in roots if r.address not in skip]
        seen = {address for address, _ in level}
        blocks: list[RawBlock] = []
        while level and len(blocks) < max_nodes:
            level = level[: max_nodes - len(blocks)]
            exprs = {a: self.types.deref_expr(t, f"{a:#x}") for a, t in level}
            values = self.evaluator.evaluate_many(exprs.values())
            following: list[tuple[int, str]] = []
            for address, struct_type in level:
                raw = values.get(exprs[address])
                fields = parse_gdb_struct_body(raw) if raw else {}
                blocks.append(RawBlock(address, struct_type, fields or None))
                decls = self.types.struct_fields(struct_type)
                for name, text in fields.items():
                    shape = self.types.field_shape(decls.get(name, ""), text)
                    target = (
                        extract_hex_address(text) if shape.kind is TypeKind.STRUCT_PTR else None
                    )
                    value = int(target, 16) if target else None
                    if value is None or value < low_guard or value in skip or value in seen:
                        continue
                    seen.add(value)
                    following.append((value, shape.target))
            level = following
        return CrawlReply(tuple(blocks))


def inspectors_with_crawler(
    settings: Settings,
    source: CSourceIndex,
    scopes: ScopeFilter,
    evaluator: Evaluator,
    types: TypeResolver,
    **options: Any,
) -> Inspectors:
    """:func:`build_inspectors` whose struct closures come from ``evaluator``."""
    return build_inspectors(
        settings,
        source,
        scopes,
        evaluator,
        types,
        extension=EvaluatorCrawler(evaluator, types),
        **options,
    )
