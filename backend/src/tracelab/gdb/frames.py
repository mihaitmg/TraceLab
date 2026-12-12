"""User call stack and scope-filtered frame variables, without leaving frame 0.

One ``-tracelab-frames`` command reads every user frame in place (no frame is ever
selected: that would retarget later ``-exec-next`` / ``-exec-finish``), so a suspended
caller's variables are always current, whatever wrote them. Which of a caller's
variables are visible is decided while the caller is the leaf and kept while it is
suspended (its line does not move, and a declaration it is still executing must stay
hidden).

When a caller variable is shadowed by a leaf variable of the same name but holds
a different pointer, it is kept under the qualified name ``fn#depth:var`` so the
pointer graph still sees the reference.
"""

from __future__ import annotations

from dataclasses import dataclass

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.gdb.extension import RawVar
from tracelab.gdb.session import GdbSession, StopLocation
from tracelab.heap.address_space import extract_hex_address

SYSTEM_ENTRY_FUNCTIONS = frozenset(
    {"__libc_start_call_main", "__libc_start_main", "_start", "exit", "__GI_exit", "_dl_fini"}
)


@dataclass(frozen=True, slots=True)
class FrameVar:
    name: str
    type: str
    value: str | None
    """``None`` for aggregates (``--simple-values`` omits them)."""
    frame_level: int
    """0 for the leaf frame, N for the N-th caller."""
    owner_func: str


@dataclass(frozen=True, slots=True)
class CallerScope:
    """A suspended caller and its variables, as captured while it was the leaf frame."""

    depth: int
    """Index into the call stack (outermost = 0)."""
    func: str
    line: int | None
    """The line the caller is suspended on (its call site)."""
    variables: tuple[FrameVar, ...]
    """Every scope-visible variable of this frame, unaffected by shadowing."""


@dataclass(frozen=True, slots=True)
class FrameSnapshot:
    call_stack: tuple[str, ...]
    variables: tuple[FrameVar, ...]
    callers: tuple[CallerScope, ...] = ()
    """Caller frames, outermost first."""

    @property
    def depth(self) -> int:
        return max(0, len(self.call_stack) - 1)


_VisibleKey = tuple[str, str, int]
"""``(name, type, occurrence)``: one declaration in a frame's variable list."""


def is_user_function(func: str) -> bool:
    """A function of the program (not the C runtime's entry or exit path)."""
    return bool(func) and func not in SYSTEM_ENTRY_FUNCTIONS and not func.startswith("_")


def _keyed[T: (RawVar, FrameVar)](
    variables: list[T] | tuple[T, ...],
) -> list[tuple[_VisibleKey, T]]:
    seen: dict[tuple[str, str], int] = {}
    keyed: list[tuple[_VisibleKey, T]] = []
    for var in variables:
        occurrence = seen.get((var.name, var.type), 0)
        seen[(var.name, var.type)] = occurrence + 1
        keyed.append(((var.name, var.type, occurrence), var))
    return keyed


class FrameInspector:
    def __init__(
        self,
        session: GdbSession,
        source: CSourceIndex,
        scopes: ScopeFilter,
        source_name: str,
        *,
        max_frames: int = 12_000,
    ) -> None:
        self.session = session
        self.source = source
        self.scopes = scopes
        self.source_name = source_name
        self.max_frames = max_frames
        self._visible: dict[int, tuple[str, frozenset[_VisibleKey]]] = {}
        """Per depth: the frame's function and its visible variables as the leaf."""

    def collect(self, location: StopLocation, *, opening: bool = False) -> FrameSnapshot:
        """Frame 0 and every user caller; ``opening``: the first stop of a recording
        window, whose frames ran lines no stop saw."""
        raw = self.session.extension.frames(self.source_name, self.max_frames)
        user = [f for f in reversed(raw) if is_user_function(f.func)]
        entries: list[tuple[str, int | None, tuple[RawVar, ...]]] = [
            (f.func, f.line or None, f.variables) for f in user
        ]
        if not entries:
            entries = [(location.func, location.line, ())]
        # The leaf's variables are GDB frame 0's, as ``-stack-list-variables`` lists them,
        # even when frame 0 is not a user function (``_helper`` in the source).
        leaf_vars = raw[0].variables if raw and raw[0].level == 0 else ()
        stack = [func for func, _, _ in entries]
        depth = len(stack) - 1
        self.scopes.sync_call_stack(stack)
        if opening:  # frames entered before a recording window: no line history
            for level, (func, line, _) in enumerate(entries):
                at = location.line if level == depth else line or 0
                self.scopes.assume_executed_before(level, func, at)
        for stale in [d for d in self._visible if d >= depth]:
            del self._visible[stale]

        leaf_keyed = [
            (key, var)
            for key, var in _keyed(leaf_vars)
            if self._shown(location.func, var, location.line, depth)
        ]
        self._visible[depth] = (location.func, frozenset(key for key, _ in leaf_keyed))
        leaf = [_frame_var(var, 0, location.func) for _, var in leaf_keyed]

        callers: list[CallerScope] = []
        for caller_depth in range(depth):
            func, line, variables = entries[caller_depth]
            level = depth - caller_depth
            cached = self._visible.get(caller_depth)
            if cached is not None and cached[0] == func:
                shown = [
                    var
                    for key, var in _keyed(variables)
                    if key in cached[1] and self.source.is_valid_user_symbol(var.name, var.type)
                ]
            else:
                # Never the leaf in this activation (a recording window opened below it).
                shown = [v for v in variables if self._shown(func, v, line or 0, caller_depth)]
            callers.append(
                CallerScope(
                    caller_depth, func, line, tuple(_frame_var(v, level, func) for v in shown)
                )
            )
        merged = _merge(depth, leaf, [(c.depth, c.func, list(c.variables)) for c in callers])
        return FrameSnapshot(tuple(stack), tuple(merged), tuple(callers))

    def _shown(self, func: str, var: RawVar, line: int, depth: int) -> bool:
        return self.source.is_valid_user_symbol(var.name, var.type) and not self.scopes.is_hidden(
            func, var.name, line, depth, var.type
        )


def _frame_var(var: RawVar, level: int, owner: str) -> FrameVar:
    return FrameVar(var.name, var.type, var.value, level, owner)


def _merge(
    depth: int, leaf: list[FrameVar], callers: list[tuple[int, str, list[FrameVar]]]
) -> list[FrameVar]:
    """The leaf's variables, then each caller's (innermost caller first).

    A caller variable shadowed by name but holding a different pointer is kept under
    ``fn#depth:var`` so the pointer graph still sees the reference.
    """
    merged = list(leaf)
    seen_names = {v.name for v in leaf}
    seen_addrs = {a for v in leaf if (a := extract_hex_address(v.value))}
    for caller_depth, caller, variables in sorted(callers, key=lambda c: -c[0]):
        level = depth - caller_depth
        for var in variables:
            addr = extract_hex_address(var.value)
            if var.name not in seen_names:
                seen_names.add(var.name)
                if addr:
                    seen_addrs.add(addr)
                merged.append(FrameVar(var.name, var.type, var.value, level, caller))
            elif addr and addr not in seen_addrs:
                seen_addrs.add(addr)
                merged.append(
                    FrameVar(
                        f"{caller}#{caller_depth}:{var.name}",
                        var.type,
                        var.value,
                        level,
                        caller,
                    )
                )
    return merged
