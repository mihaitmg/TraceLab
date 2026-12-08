"""Real-time memory-safety diagnostics: dangling pointers, use-after-free, out-of-bounds.

Before the program steps over a line, :meth:`MemorySafetyMonitor.prepare` judges
every memory access on it (:mod:`tracelab.analysis.memory_access`) against the
state that access will see:

* a dereference through a pointer whose block the heap ledger holds as released
  (an observed ``free()``, or glibc tcache metadata found in it) is a
  use-after-free;
* a subscript outside ``[0, length)`` is out of bounds, when the length is proven:
  the DWARF dimensions of a fixed array, or the byte size captured when the heap
  block a pointer addresses was allocated. Inferred buffer lengths never are.

The verdicts surface on the next stop, once the line has executed: as
:class:`MemoryWarning` entries, and as a taint on the local that received a value
read from freed or out-of-bounds memory. A taint lasts until a line run in that
frame assigns the variable again, or the frame returns. Dangling pointer locals
are recomputed at every stop from the variables' current values.

Values already collected for the stop (frame variables) are reused, so the usual
``p->field`` and ``a[i]`` cost no debugger round trip. Nested bases are evaluated
level by level, and a base is only sent to GDB once every pointer it goes through
is known to be valid, so no NULL dereference expression is ever built.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from tracelab.analysis.c_lexicon import IDENT, INT_LITERAL_RE, is_side_effect_free
from tracelab.analysis.context import StopContext
from tracelab.analysis.memory_access import Allocation, MemoryAccess, PathStep, analyze_line
from tracelab.contracts.snapshot import LocalHazard, MemoryWarning
from tracelab.dwarf.ptype_parser import POINTER_TYPE_RE, strip_qualifiers
from tracelab.dwarf.type_resolver import TypeKind
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.gdb.mi_values import parse_scalar
from tracelab.heap.address_space import extract_hex_address, is_valid_heap_or_data_address
from tracelab.inspect.classifier import display_name
from tracelab.inspect.context import Inspectors

FrameKey = tuple[int, str]
"""``(call-stack depth, function)`` of one activation."""

_ARRAY_TYPE_RE = re.compile(r"^(.*?)\s*\[(\d+)\]((?:\s*\[\d+\])*)$")
_POSTFIX_STEP_RE = re.compile(rf"^({IDENT})\s*(?:\+\+|--)$")
_PREFIX_STEP_RE = re.compile(rf"^(\+\+|--)\s*({IDENT})$")
_ARRAY_VALUE = "{array}"
"""Stand-in value for a base whose static type is a fixed array (nothing to dereference)."""


def leading_dimension(decl: str) -> int | None:
    """``N`` of ``T [N]`` / ``T [N][M]``; ``None`` for anything that is not a fixed array."""
    match = _ARRAY_TYPE_RE.match(strip_qualifiers(decl))
    return int(match.group(2)) if match else None


def subscript_type(decl: str) -> str | None:
    """Type of ``x[i]`` for ``x`` of type ``decl`` when it is spelled as an array or pointer."""
    clean = strip_qualifiers(decl)
    match = _ARRAY_TYPE_RE.match(clean)
    if match:
        rest = match.group(3).strip()
        return f"{match.group(1).strip()} {rest}".strip() if rest else match.group(1).strip()
    pointer = POINTER_TYPE_RE.match(clean)
    return pointer.group(1).strip() if pointer else None


def path_prefixes(access: MemoryAccess) -> dict[str, tuple[PathStep, ...]]:
    """Every prefix of ``access.base`` (spelled as the analyzer spells it) and its path."""
    prefix = access.root
    out: dict[str, tuple[PathStep, ...]] = {prefix: ()}
    for k, step in enumerate(access.path):
        prefix = f"{prefix}[{step.arg}]" if step.op == "[]" else f"{prefix}{step.op}{step.arg}"
        out[prefix] = access.path[: k + 1]
    return out


def _is_array_value(raw: str | None) -> bool:
    return raw is not None and raw.lstrip().startswith(("{", '"'))


def _usable_base(raw: str | None) -> bool:
    """A value that may be gone through: a valid address, or an array (no dereference)."""
    return raw is not None and (_is_array_value(raw) or extract_hex_address(raw) is not None)


def _alive(key: FrameKey, call_stack: Sequence[str]) -> bool:
    depth, func = key
    return depth < len(call_stack) and call_stack[depth] == func


@dataclass(frozen=True, slots=True)
class SafetyReport:
    warnings: list[MemoryWarning] = field(default_factory=list)
    leaf: dict[str, LocalHazard] = field(default_factory=dict)
    """Hazards of the leaf frame's locals."""
    callers: dict[int, dict[str, LocalHazard]] = field(default_factory=dict)
    """Hazards of each caller frame's locals, by call-stack depth."""


@dataclass(frozen=True, slots=True)
class _ExecutedLine:
    """Verdicts on the line about to run, held until the stop after it."""

    frame: FrameKey
    warnings: tuple[MemoryWarning, ...]
    taints: Mapping[str, LocalHazard]
    assigned: frozenset[str]


@dataclass(frozen=True, slots=True)
class _PendingAllocation:
    call_stack: tuple[str, ...]
    lvalue: str
    size: int


@dataclass(slots=True)
class _Check:
    """One access being judged."""

    access: MemoryAccess
    types: dict[str, str | None]
    """Static type of every prefix of the base (``None`` where the path cannot be typed)."""
    bound: int | None = None
    """Proven element count of the indexed array."""
    needs_pointer: bool = True
    address: str | None = None
    """The block the base points to."""
    index_expr: str | None = None
    length_expr: str | None = None
    """``sizeof`` expression completing the bound (element size, or array length)."""
    extent: int | None = None
    """Allocation size in bytes of the addressed block (``length_expr`` is its element size)."""

    @property
    def base_type(self) -> str | None:
        return self.types.get(self.access.base)


class MemorySafetyMonitor:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._executed: _ExecutedLine | None = None
        self._allocations: list[_PendingAllocation] = []
        self._taints: dict[FrameKey, dict[str, LocalHazard]] = {}
        self._type_sizes: dict[str, int | None] = {}

    # ------------------------------------------------------------------ before the step
    def prepare(self, frame: FrameSnapshot, ctx: StopContext) -> None:
        """Judge the accesses of ``ctx.line`` and capture the sizes of its allocations."""
        self._executed = None
        self._allocations = []
        effects = analyze_line(self.ins.source.clean_line(ctx.line))
        if not (effects.accesses or effects.assigned or effects.allocations):
            return
        leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
        warnings: list[MemoryWarning] = []
        taints: dict[str, LocalHazard] = {}
        if effects.accesses:
            warnings, taints = self._judge(effects.accesses, leaf, ctx)
        self._executed = _ExecutedLine(
            (ctx.depth, ctx.func), tuple(warnings), taints, effects.assigned
        )
        if effects.allocations:
            self._allocations = self._capture_sizes(effects.allocations, frame.call_stack)

    # ------------------------------------------------------------------ at the next stop
    def resolve_allocations(self, frame: FrameSnapshot) -> None:
        """Record the blocks the allocations of the line just executed returned.

        Must run before the frame is classified: a released address handed out again
        is dropped from the heap ledger, so the new block is not drawn as freed.
        """
        pending, self._allocations = self._allocations, []
        live = [p for p in pending if p.call_stack == frame.call_stack]
        if not live:
            return
        leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
        values = self._values([p.lvalue for p in live], leaf)
        for alloc in live:
            address = extract_hex_address(values.get(alloc.lvalue))
            if address is None or not is_valid_heap_or_data_address(address):
                continue
            self.ins.heap.forget(address)
            self.ins.bounds.record_allocation(address, alloc.size)

    def observe(self, frame: FrameSnapshot, ctx: StopContext) -> SafetyReport:
        """Warnings of the line just executed and the hazards of every visible local."""
        stack = frame.call_stack
        self._taints = {k: t for k, t in self._taints.items() if _alive(k, stack)}
        executed, self._executed = self._executed, None
        warnings: list[MemoryWarning] = []
        if executed is not None:
            warnings = list(executed.warnings)
            if _alive(executed.frame, stack):
                previous = self._taints.get(executed.frame, {})
                kept = {n: h for n, h in previous.items() if n not in executed.assigned}
                kept.update(executed.taints)
                if kept:
                    self._taints[executed.frame] = kept
                else:
                    self._taints.pop(executed.frame, None)

        leaf_vars = [v for v in frame.variables if v.frame_level == 0]
        callers: dict[int, dict[str, LocalHazard]] = {}
        for scope in frame.callers:
            hazards = self._hazards((scope.depth, scope.func), scope.variables)
            if hazards:
                callers[scope.depth] = hazards
        return SafetyReport(
            warnings=warnings,
            leaf=self._hazards((ctx.depth, ctx.func), leaf_vars),
            callers=callers,
        )

    # ------------------------------------------------------------------ hazards
    def _hazards(self, key: FrameKey, variables: Iterable[FrameVar]) -> dict[str, LocalHazard]:
        taints = self._taints.get(key, {})
        out: dict[str, LocalHazard] = {}
        for var in variables:
            taint = taints.get(display_name(var.name))
            if taint is not None:
                out[var.name] = taint
            dangling = self._dangling(var)
            if dangling is not None:
                out[var.name] = dangling
        return out

    def _dangling(self, var: FrameVar) -> LocalHazard | None:
        if var.value is None or "[" in var.type:
            return None
        address = extract_hex_address(var.value)
        if address is None:
            return None
        block = self.ins.heap.get(address)
        if block is None or not block.is_released:
            return None
        if not self.ins.types.resolve(var.type).is_pointer:
            return None
        return LocalHazard(kind="dangling", address=address, freed_via=block.freed_via)

    # ------------------------------------------------------------------ judging
    def _judge(
        self, accesses: Sequence[MemoryAccess], leaf: Mapping[str, FrameVar], ctx: StopContext
    ) -> tuple[list[MemoryWarning], dict[str, LocalHazard]]:
        checks = [c for a in accesses if (c := self._plan(a, leaf, ctx)) is not None]
        self._resolve_bases(checks, leaf)

        warnings: list[MemoryWarning] = []
        taints: dict[str, LocalHazard] = {}
        bounded: list[_Check] = []
        for check in checks:
            block = self.ins.heap.get(check.address) if check.address else None
            if block is not None and block.is_released:
                access = check.access
                warnings.append(
                    MemoryWarning(
                        kind="use_after_free",
                        access=access.mode,
                        line=ctx.line,
                        function=ctx.func,
                        expression=access.expression,
                        pointer=access.base,
                        address=check.address,
                        freed_via=block.freed_via,
                        target=access.target,
                    )
                )
                if access.target:
                    taints.setdefault(
                        access.target,
                        LocalHazard(
                            kind="uaf_read",
                            address=check.address,
                            freed_via=block.freed_via,
                            line=ctx.line,
                            expression=access.expression,
                        ),
                    )
            elif check.access.kind == "subscript":
                bounded.append(check)

        for check, index, bound in self._bounds(bounded, leaf):
            if 0 <= index < bound:
                continue
            access = check.access
            warnings.append(
                MemoryWarning(
                    kind="out_of_bounds",
                    access=access.mode,
                    line=ctx.line,
                    function=ctx.func,
                    expression=access.expression,
                    pointer=access.base,
                    index=index,
                    length=bound,
                    target=access.target,
                )
            )
            if access.target:
                taints.setdefault(
                    access.target,
                    LocalHazard(kind="oob_read", line=ctx.line, expression=access.expression),
                )
        return _dedupe(warnings), taints

    def _plan(
        self, access: MemoryAccess, leaf: Mapping[str, FrameVar], ctx: StopContext
    ) -> _Check | None:
        if not self._root_visible(access.root, leaf, ctx):
            return None
        root_var = leaf.get(access.root)
        types = {
            prefix: (self._static_type(root_var.type, path) if root_var else None)
            for prefix, path in path_prefixes(access).items()
        }
        check = _Check(access, types)
        dimension = leading_dimension(check.base_type) if check.base_type else None
        if dimension is not None:
            if access.kind != "subscript":
                return None  # ``*arr`` / ``arr->f`` address element 0 of a fixed array
            check.bound = dimension
            check.needs_pointer = False
        return check

    def _root_visible(self, root: str, leaf: Mapping[str, FrameVar], ctx: StopContext) -> bool:
        """A visible leaf variable, or a global (never a local whose scope has not begun)."""
        if root in leaf:
            return True
        if root in self.ins.source.functions:
            return False
        return not self.ins.scopes.scopes_for(ctx.func, ctx.line).get(root)

    def _static_type(self, root_type: str, path: Sequence[PathStep]) -> str | None:
        """Declared type of ``root(path)`` from DWARF (``None`` when it cannot be followed)."""
        current: str | None = root_type
        types = self.ins.types
        for step in path:
            if current is None:
                return None
            if step.op == "[]":
                element = subscript_type(current)
                if element is None:
                    info = types.resolve(current)
                    pointee = {TypeKind.PRIMITIVE_PTR, TypeKind.STRUCT_PTR}
                    element = info.target if info.kind in pointee else None
                current = element
            else:
                info = types.resolve(current)
                wanted = TypeKind.STRUCT_PTR if step.op == "->" else TypeKind.STRUCT_VAL
                if info.kind is not wanted:
                    return None
                current = types.struct_fields(info.target).get(step.arg)
        return current

    def _resolve_bases(self, checks: Sequence[_Check], leaf: Mapping[str, FrameVar]) -> None:
        """Pointer value of every base to dereference, evaluated level by level."""
        guards: dict[str, tuple[str, ...]] = {}
        types: dict[str, str | None] = {}
        for check in checks:
            if not check.needs_pointer:
                continue
            access = check.access
            guards[access.base] = access.guards
            for k, guard in enumerate(access.guards):
                guards.setdefault(guard, access.guards[:k])
            types.update(check.types)
        if not guards:
            return

        values: dict[str, str | None] = {}
        for level in sorted({len(g) for g in guards.values()}):
            batch: list[str] = []
            for expr, needed in guards.items():
                if len(needed) != level:
                    continue
                declared = types.get(expr)
                if declared is not None and leading_dimension(declared) is not None:
                    values[expr] = _ARRAY_VALUE
                elif all(_usable_base(values.get(g)) for g in needed):
                    batch.append(expr)
            values.update(self._values(batch, leaf))

        for check in checks:
            if not check.needs_pointer:
                continue
            base = check.access.base
            raw = values.get(base)
            if _is_array_value(raw):
                check.needs_pointer = False  # an array of a type the path could not follow
                check.length_expr = f"sizeof({base}) / sizeof(({base})[0])"
            else:
                check.address = extract_hex_address(raw)

    def _bounds(
        self, checks: Sequence[_Check], leaf: Mapping[str, FrameVar]
    ) -> list[tuple[_Check, int, int]]:
        """``(check, index value, proven length)`` for every subscript whose bound is proven."""
        batch: list[str] = []
        indices: dict[int, int] = {}
        for pos, check in enumerate(checks):
            if check.bound is None and check.length_expr is None:
                if check.address is None:
                    continue
                extent = self.ins.bounds.allocation_size(check.address)
                if extent is None:
                    continue
                check.extent = extent
                check.length_expr = self._element_size_expr(check)
            index = self._index(check.access.index or "", leaf)
            if isinstance(index, int):
                indices[pos] = index
            elif index is not None:
                check.index_expr = index
                batch.append(index)
            else:
                continue
            if check.length_expr and check.length_expr not in self._type_sizes:
                batch.append(check.length_expr)
        values = self.ins.evaluator.evaluate_many(batch) if batch else {}

        out: list[tuple[_Check, int, int]] = []
        for pos, check in enumerate(checks):
            index = indices.get(pos)
            if index is None and check.index_expr is not None:
                index = _as_int(values.get(check.index_expr))
            if index is None:
                continue
            bound = check.bound
            if bound is None and check.length_expr:
                measured = self._measure(check.length_expr, values)
                if measured is not None and check.extent is not None:
                    bound = check.extent // measured if measured > 0 else None
                else:
                    bound = measured
            if bound is not None and bound > 0:
                out.append((check, index, bound))
        return out

    def _element_size_expr(self, check: _Check) -> str:
        element = subscript_type(check.base_type) if check.base_type else None
        return f"sizeof({element})" if element else f"sizeof(({check.access.base})[0])"

    def _measure(self, expr: str, values: Mapping[str, str | None]) -> int | None:
        if expr in self._type_sizes:
            return self._type_sizes[expr]
        measured = _as_int(values.get(expr))
        if expr.startswith("sizeof(") and expr.count("sizeof") == 1 and "(" not in expr[7:-1]:
            self._type_sizes[expr] = measured  # a type's size never changes
        return measured

    @staticmethod
    def _index(text: str, leaf: Mapping[str, FrameVar]) -> int | str | None:
        """The subscript's value when it is already known, else a safe expression for it."""
        expr = text.strip()
        if INT_LITERAL_RE.match(expr):
            return int(expr)
        prefix = _PREFIX_STEP_RE.match(expr)
        if prefix:
            sign = "+" if prefix.group(1) == "++" else "-"
            return f"{prefix.group(2)} {sign} 1"
        postfix = _POSTFIX_STEP_RE.match(expr)
        if postfix:
            expr = postfix.group(1)  # the subscript uses the value before the step
        var = leaf.get(expr)
        if var is not None and var.value is not None:
            value = _as_int(var.value)
            if value is not None:
                return value
        return expr if expr and is_side_effect_free(expr) else None

    # ------------------------------------------------------------------ allocations
    def _capture_sizes(
        self, allocations: Sequence[Allocation], call_stack: tuple[str, ...]
    ) -> list[_PendingAllocation]:
        sizes = self.ins.evaluator.evaluate_many(
            a.size_expr for a in allocations if not INT_LITERAL_RE.match(a.size_expr)
        )
        pending: list[_PendingAllocation] = []
        for alloc in allocations:
            literal = INT_LITERAL_RE.match(alloc.size_expr)
            size = int(alloc.size_expr) if literal else _as_int(sizes.get(alloc.size_expr))
            if size is not None and size > 0:
                pending.append(_PendingAllocation(call_stack, alloc.lvalue, size))
        return pending

    def _values(self, exprs: Sequence[str], leaf: Mapping[str, FrameVar]) -> dict[str, str | None]:
        """Values of ``exprs``: from the frame's variables when collected, else from GDB."""
        values: dict[str, str | None] = {}
        missing: list[str] = []
        for expr in exprs:
            var = leaf.get(expr)
            if var is not None and var.value is not None:
                values[expr] = var.value
            else:
                missing.append(expr)
        if missing:
            values.update(self.ins.evaluator.evaluate_many(missing))
        return values


def _as_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    value = parse_scalar(raw)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _dedupe(warnings: Iterable[MemoryWarning]) -> list[MemoryWarning]:
    seen: set[tuple[str, str | None, str]] = set()
    out: list[MemoryWarning] = []
    for warning in warnings:
        key = (warning.kind, warning.access, warning.expression)
        if key not in seen:
            seen.add(key)
            out.append(warning)
    return out
