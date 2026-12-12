"""User call stack and scope-filtered frame variables, without leaving frame 0.

With the GDB extension (``Settings.gdb_extension_reads``), one ``-tracelab-frames``
command reads every user frame in place, so a suspended caller's variables are always
current, whatever wrote them. Which of a caller's variables are visible is decided while
the caller is the leaf and kept while it is suspended (its line does not move, and a
declaration it is still executing must stay hidden).

Legacy MI path (removed once the extension reaches parity): only the leaf frame is
queried (``-stack-list-variables`` on the selected frame). Caller frames are served
from a depth-keyed cache captured while each caller was itself the leaf; selecting
another frame with ``--frame N`` is never done because it would retarget subsequent
``-exec-next`` / ``-exec-finish`` commands.

When a caller variable is shadowed by a leaf variable of the same name but holds
a different pointer, it is kept under the qualified name ``fn#depth:var`` so the
pointer graph still sees the reference.

A suspended caller's variables only change when a callee writes through a pointer
to them, which needs their address (``swap(&x, &y)``). For such address-taken
variables the address is captured once while the frame is the leaf, and the cached
value is re-read through it (``*(int *)(0x7ffe…)``) at every stop below it, still
without selecting another frame.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.pointer_usage import address_taken_names
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.extension import RawVar
from tracelab.gdb.session import GdbSession, StopLocation
from tracelab.heap.address_space import extract_hex_address

SYSTEM_ENTRY_FUNCTIONS = frozenset(
    {"__libc_start_call_main", "__libc_start_main", "_start", "exit", "__GI_exit", "_dl_fini"}
)

_TYPE_PREFIX_RE = re.compile(r"^\([^()]*\)\s*")
"""``(Node *) 0x4052a0`` -> ``0x4052a0``: an evaluated pointer carries its type."""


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


def user_frames(raw_frames: list[Any], source_name: str) -> list[tuple[str, int | None]]:
    """Outermost-first ``(function, line)`` of the user frames in ``-stack-list-frames``."""
    stack: list[tuple[str, int | None]] = []
    for entry in reversed(raw_frames):
        frame = entry.get("frame", entry) if isinstance(entry, dict) else {}
        func = str(frame.get("func") or "")
        file_raw = str(frame.get("file") or frame.get("fullname") or "")
        if not is_user_function(func):
            continue
        if file_raw and Path(file_raw).name == source_name:
            line = str(frame.get("line") or "")
            stack.append((func, int(line) if line.isdigit() else None))
    return stack


def user_call_stack(raw_frames: list[Any], source_name: str) -> list[str]:
    """Outermost-first user functions from a ``-stack-list-frames`` payload."""
    return [func for func, _ in user_frames(raw_frames, source_name)]


def _rereadable(var: FrameVar) -> bool:
    """A scalar or pointer whose type can be spelled in a ``*(T *)(addr)`` cast."""
    return var.value is not None and "[" not in var.type and "(" not in var.type


class FrameInspector:
    def __init__(
        self,
        session: GdbSession,
        source: CSourceIndex,
        scopes: ScopeFilter,
        source_name: str,
        *,
        extension_reads: bool = True,
        max_frames: int = 12_000,
    ) -> None:
        self.session = session
        self.source = source
        self.scopes = scopes
        self.source_name = source_name
        self.extension_reads = extension_reads
        self.max_frames = max_frames
        self.evaluator = ExpressionEvaluator(session)
        self._visible: dict[int, tuple[str, frozenset[_VisibleKey]]] = {}
        """Per depth: the frame's function and its visible variables as the leaf."""
        self._by_depth: dict[int, tuple[str, list[FrameVar]]] = {}
        self._addresses: dict[int, dict[tuple[str, str], str]] = {}
        """Per depth: ``(function, variable) -> &variable`` for address-taken locals."""

    def collect(self, location: StopLocation) -> FrameSnapshot:
        if self.extension_reads:
            return self._collect_live(location)
        return self._collect_legacy(location)

    # ------------------------------------------------------------- extension
    def _collect_live(self, location: StopLocation) -> FrameSnapshot:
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

    # ------------------------------------------------------------- legacy MI
    def _collect_legacy(self, location: StopLocation) -> FrameSnapshot:
        frames_reply, vars_reply = self.session.commands(
            ["-stack-list-frames", "-stack-list-variables --simple-values"]
        )
        raw_frames = frames_reply.payload.get("stack", []) if frames_reply.ok else []
        entries = user_frames(raw_frames if isinstance(raw_frames, list) else [], self.source_name)
        if not entries:
            entries = [(location.func, location.line)]
        stack = [func for func, _ in entries]
        depth = len(stack) - 1

        self.scopes.sync_call_stack(stack)
        for stale in [d for d in self._by_depth if d >= depth]:
            del self._by_depth[stale]
        for stale in [d for d in self._addresses if d > depth]:
            del self._addresses[stale]

        raw_vars = vars_reply.payload.get("variables", []) if vars_reply.ok else []
        leaf: list[FrameVar] = []
        for raw in raw_vars if isinstance(raw_vars, list) else []:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name", ""))
            vtype = str(raw.get("type", ""))
            if not self.source.is_valid_user_symbol(name, vtype):
                continue
            if self.scopes.is_hidden(location.func, name, location.line, depth, vtype):
                continue
            value = raw.get("value")
            leaf.append(
                FrameVar(
                    name=name,
                    type=vtype,
                    value=None if value is None else str(value),
                    frame_level=0,
                    owner_func=location.func,
                )
            )
        self._by_depth[depth] = (location.func, leaf)
        self._sync_addresses(depth, location, leaf)
        callers = tuple(self._caller(d, stack[d], entries[d][1], depth) for d in range(depth))
        cached = [(d, *self._by_depth[d]) for d in range(depth) if d in self._by_depth]
        return FrameSnapshot(tuple(stack), tuple(_merge(depth, leaf, cached)), callers)

    def _caller(self, depth: int, func: str, line: int | None, leaf_depth: int) -> CallerScope:
        entry = self._by_depth.get(depth)
        variables = entry[1] if entry is not None and entry[0] == func else []
        level = leaf_depth - depth
        return CallerScope(
            depth,
            func,
            line,
            tuple(FrameVar(v.name, v.type, v.value, level, func) for v in variables),
        )

    def _sync_addresses(self, depth: int, location: StopLocation, leaf: list[FrameVar]) -> None:
        """Capture ``&var`` of new address-taken leaf locals; re-read such caller locals.

        An address is dropped as soon as its variable leaves scope, so a later
        declaration of the same name in another block is captured afresh.
        """
        known = self._addresses.setdefault(depth, {})
        visible = {v.name for v in leaf}
        for key in [k for k in known if k[0] != location.func or k[1] not in visible]:
            del known[key]
        taken = address_taken_names(self.source.function_body(location.func, location.line))
        capture = [
            v.name
            for v in leaf
            if v.name in taken and (location.func, v.name) not in known and _rereadable(v)
        ]

        reread: list[tuple[list[FrameVar], int, str]] = []
        for caller_depth in range(depth):
            entry = self._by_depth.get(caller_depth)
            addresses = self._addresses.get(caller_depth)
            if entry is None or not addresses:
                continue
            func, variables = entry
            for index, var in enumerate(variables):
                addr = addresses.get((func, var.name))
                if addr is not None and _rereadable(var):
                    reread.append((variables, index, f"*({var.type} *)({addr})"))
        if not capture and not reread:
            return

        values = self.evaluator.evaluate_many(
            [f"&{name}" for name in capture] + [expr for _, _, expr in reread]
        )
        for name in capture:
            addr = extract_hex_address(values.get(f"&{name}"))
            if addr is not None:
                known[(location.func, name)] = addr
        for variables, index, expr in reread:
            value = values.get(expr)
            if value is not None:
                old = variables[index]
                fresh = _TYPE_PREFIX_RE.sub("", value)
                variables[index] = FrameVar(
                    old.name, old.type, fresh, old.frame_level, old.owner_func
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
