"""Matrix reads: ``T **`` row-pointer matrices and the matrix snapshot shape.

Row pointers are read in one batch, then every live row in another. Rows and
columns are counted from the heap ledger (``malloc(3 * sizeof(int *))``,
``calloc(SIZE, ...)``) and inferred syntactically only where the ledger proves
nothing. A NULL, freed or unallocated row keeps its index as an empty row, and a
matrix access into such a row is dropped.
"""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet

from tracelab.analysis.buffer_bounds import allocation_size_identifiers
from tracelab.contracts.snapshot import ArraySnapshot, MatrixAccess, Scalar
from tracelab.gdb.mi_values import format_scalar_val, parse_gdb_array
from tracelab.heap.address_space import is_null_or_invalid_address
from tracelab.inspect.array_reads import (
    frame_view,
    parse_address_slots,
    pointer_slice_expr,
    typed_slice_expr,
)
from tracelab.inspect.classifier import ClassifiedFrame, PointerVar
from tracelab.inspect.context import Inspectors, StepFrame


def align_matrix_rows(row_count: int, readable: Mapping[int, list[Scalar]]) -> list[list[Scalar]]:
    """Rows of a ``T **`` matrix at their real indices.

    A slot whose row pointer is NULL, freed (``free(grid[r])``) or not yet allocated
    becomes an empty row instead of letting the next live row slide into its index.
    """
    return [list(readable.get(i, [])) for i in range(row_count)]


def guard_matrix_access(
    access: MatrixAccess | None, missing_rows: AbstractSet[int]
) -> MatrixAccess | None:
    """Drop an access whose row has no readable block: there is no cell to target."""
    if access is None or access.row_val is None or access.row_val not in missing_rows:
        return access
    return None


class MatrixReader:
    """Reads ``T **`` row-pointer matrices and shapes every matrix snapshot."""

    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._row_alloc_cache: dict[str, list[str]] = {}

    def row_alloc_candidates(self, leaf: str) -> list[str]:
        """Identifiers sizing ``m[i] = malloc(cols * ...)`` row allocations."""
        cached = self._row_alloc_cache.get(leaf)
        if cached is None:
            cached = allocation_size_identifiers(self.ins.source.code_text, leaf, rows=True)
            self._row_alloc_cache[leaf] = cached
        return cached

    def _column_count(
        self, frame: ClassifiedFrame, step: StepFrame, mat: PointerVar, rows: int, row0: str
    ) -> int:
        ins = self.ins
        proven = ins.buffer_sizes.length(row0, mat.target, mat.name)
        if proven is not None:  # the row block's own size, even a proven 0
            return min(proven, ins.settings.max_matrix_dim)
        known = ins.bounds.known_length(row0)
        if known:
            return min(known, ins.settings.max_matrix_dim)
        cursors = ins.cursors.proven_indices(step.ctx.func, mat.name, step.ctx.line)
        for cand in self.row_alloc_candidates(mat.name):
            value = frame.scalars.get(cand)
            if value is not None and value >= 1:  # an allocation size, even if subscripted
                return min(value, ins.settings.max_matrix_dim)
        non_cursor = [
            v
            for k, v in frame.scalars.items()
            if k not in cursors and 1 <= v <= ins.settings.max_matrix_dim
        ]
        return non_cursor[-1] if non_cursor else rows

    def _row_widths(
        self, mat: PointerVar, live: list[tuple[int, str]], cols: int
    ) -> dict[int, int]:
        """Each live row's own proven length (a jagged row is never over-read into the
        next block); the shared ``cols`` only where the ledger proves nothing."""
        ins = self.ins
        widths: dict[int, int] = {}
        for idx, addr in live:
            own = ins.buffer_sizes.length(addr, mat.target, mat.name)
            widths[idx] = cols if own is None else min(own, ins.settings.max_matrix_dim)
        return widths

    def pointer_matrices(self, frame: ClassifiedFrame, step: StepFrame) -> list[ArraySnapshot]:
        ins = self.ins
        out: list[ArraySnapshot] = []
        for mat in frame.pointer_matrices:
            if ins.heap.is_released(mat.address):
                continue  # allocator memory: a length remembered while live is stale
            rows_len = ins.buffer_sizes.length(mat.address, f"{mat.target} *", mat.name)
            if rows_len is None:
                rows_len = ins.bounds.infer(step.ctx, mat.name, {}, frame.scalars, mat.address)
            if not rows_len or not 1 <= rows_len <= ins.settings.max_matrix_dim:
                continue
            row_ptrs = parse_address_slots(
                ins.evaluator.evaluate(pointer_slice_expr(mat.address, rows_len)), rows_len
            )
            live = [
                (i, a)
                for i, a in enumerate(row_ptrs)
                if a and not is_null_or_invalid_address(a) and not ins.heap.is_released(a)
            ]
            if not live:
                continue
            cols = self._column_count(frame, step, mat, rows_len, live[0][1])
            ins.bounds.remember(live[0][1], cols)
            widths = self._row_widths(mat, live, cols)
            row_exprs = {
                i: typed_slice_expr(mat.target, a, widths[i]) for i, a in live if widths[i]
            }
            values = ins.evaluator.evaluate_many(row_exprs.values())
            readable: dict[int, list[Scalar]] = {}
            for idx, expr in row_exprs.items():
                raw = values.get(expr)
                if raw:
                    readable[idx] = [
                        format_scalar_val(x) for x in parse_gdb_array(raw, widths[idx])
                    ]
            if readable:
                cols = max(widths[i] for i in readable)  # a triangle is as wide as its last row
                rows = align_matrix_rows(rows_len, readable)
                out.append(
                    self.snapshot(
                        frame,
                        step,
                        name=mat.name,
                        elem_type=mat.target,
                        rows=rows,
                        cols=cols,
                        level=mat.frame_level,
                        missing_rows={i for i in range(rows_len) if i not in readable},
                    )
                )
        return out

    def snapshot(
        self,
        frame: ClassifiedFrame,
        step: StepFrame,
        *,
        name: str,
        elem_type: str,
        rows: list[list[Scalar]],
        cols: int,
        level: int,
        missing_rows: AbstractSet[int] = frozenset(),
    ) -> ArraySnapshot:
        view = frame_view(frame, step, level, self.ins.evaluator.evaluate_int)
        access, ordered = self.ins.matrices.resolve(
            view.ctx,
            name,
            num_rows=len(rows),
            num_cols=cols,
            scalars=view.scalars,
            evaluate=view.evaluate,
        )
        access = guard_matrix_access(access, missing_rows)
        return ArraySnapshot(
            name=name,
            type=f"{elem_type}[{len(rows)}][{cols}]",
            kind="matrix",
            element_type=elem_type,
            capacity=len(rows) * cols,
            dimensions=[len(rows), cols],
            rows=rows,
            access=access,
            active_indices=ordered,
            frame_depth=view.depth,
        )
