"""Resolve which ``m[row][col]`` cell the current line (or function) is touching."""

from __future__ import annotations

import re
from collections.abc import Mapping

from tracelab.analysis.c_lexicon import (
    INT_LITERAL_RE,
    extract_ordered_identifiers,
    is_side_effect_free,
)
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import IntEvaluator, StopContext
from tracelab.analysis.index_cursors import IndexCursorAnalyzer
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.contracts.snapshot import MatrixAccess

SubscriptPair = tuple[str, str]


class MatrixAccessResolver:
    def __init__(
        self, source: CSourceIndex, scopes: ScopeFilter, cursors: IndexCursorAnalyzer
    ) -> None:
        self.source = source
        self.scopes = scopes
        self.cursors = cursors
        self._body_pairs: dict[tuple[str, str], list[SubscriptPair]] = {}

    def _pair_re(self, name: str) -> re.Pattern[str]:
        return re.compile(rf"\b{re.escape(name)}\s*\[\s*([^\]]+?)\s*\]\s*\[\s*([^\]]+?)\s*\]")

    def _candidate_pairs(self, ctx: StopContext, name: str) -> list[SubscriptPair]:
        pair_re = self._pair_re(name)
        pairs: list[SubscriptPair] = []
        if ctx.line not in self.scopes.declaration_lines(ctx.func, name):
            for match in pair_re.finditer(self.source.clean_line(ctx.line)):
                pairs.append((match.group(1).strip(), match.group(2).strip()))

        key = (ctx.func, name)
        body_pairs = self._body_pairs.get(key)
        if body_pairs is None:
            body_pairs = []
            for match in pair_re.finditer(self.source.function_body(ctx.func, ctx.line)):
                pair = (match.group(1).strip(), match.group(2).strip())
                if pair[0].isdigit() and pair[1].isdigit():
                    continue
                if pair not in body_pairs:
                    body_pairs.append(pair)
            self._body_pairs[key] = body_pairs
        pairs.extend(p for p in body_pairs if p not in pairs)
        return pairs

    def resolve(
        self,
        ctx: StopContext,
        matrix_name: str,
        *,
        num_rows: int,
        num_cols: int,
        scalars: Mapping[str, int],
        evaluate: IntEvaluator,
    ) -> tuple[MatrixAccess | None, dict[str, int]]:
        """Return the access metadata (if any) and the ordered active index cursors."""
        name = matrix_name.rsplit(":", maxsplit=1)[-1].strip()

        def resolve_dim(expr: str) -> tuple[str | None, int | None]:
            if expr in scalars:
                return expr, scalars[expr]
            if INT_LITERAL_RE.match(expr):
                return expr, int(expr)
            idents = extract_ordered_identifiers(expr)
            if idents and not any(tok in scalars for tok in idents):
                return idents[0], None
            if is_side_effect_free(expr):
                value = evaluate(expr)
                if value is not None:
                    return expr, value
            if idents and idents[0] in scalars:
                return idents[0], scalars[idents[0]]
            return (expr if idents else None), None

        row_var: str | None = None
        row_val: int | None = None
        col_var: str | None = None
        col_val: int | None = None
        for row_expr, col_expr in self._candidate_pairs(ctx, name):
            r_sym, r_val = resolve_dim(row_expr)
            c_sym, c_val = resolve_dim(col_expr)
            if r_sym is not None or c_sym is not None:
                row_var, row_val, col_var, col_val = r_sym, r_val, c_sym, c_val
                if r_val is not None and c_val is not None:
                    break

        ordered: dict[str, int] = {}
        if row_var and row_val is not None and 0 <= row_val < num_rows:
            ordered[row_var] = row_val
        if col_var and col_val is not None and 0 <= col_val < num_cols:
            ordered[col_var] = col_val
        for key, value in self.cursors.active_indices(
            ctx, name, scalars, max(num_rows, num_cols)
        ).items():
            ordered.setdefault(key, value)

        if row_var is None and col_var is None:
            return None, ordered

        target_repr: str | None = None
        if row_var and col_var and row_val is not None and col_val is not None:
            target_repr = f"{name}[{row_var}][{col_var}] -> {name}[{row_val}][{col_val}]"
        elif row_var and row_val is not None:
            target_repr = f"{name}[{row_var}][...] -> row [{row_val}]"
        access = MatrixAccess(
            row_var=row_var,
            row_val=row_val,
            col_var=col_var,
            col_val=col_val,
            target_repr=target_repr,
        )
        return access, ordered
