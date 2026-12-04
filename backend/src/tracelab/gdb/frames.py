"""User call stack and scope-filtered frame variables, without leaving frame 0.

Only the leaf frame is queried (``-stack-list-variables`` on the selected frame).
Caller frames are served from a depth-keyed cache captured while each caller was
itself the leaf; selecting another frame with ``--frame N`` is never done because
it would retarget subsequent ``-exec-next`` / ``-exec-finish`` commands.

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


def user_frames(raw_frames: list[Any], source_name: str) -> list[tuple[str, int | None]]:
    """Outermost-first ``(function, line)`` of the user frames in ``-stack-list-frames``."""
    stack: list[tuple[str, int | None]] = []
    for entry in reversed(raw_frames):
        frame = entry.get("frame", entry) if isinstance(entry, dict) else {}
        func = str(frame.get("func") or "")
        file_raw = str(frame.get("file") or frame.get("fullname") or "")
        if not func or func in SYSTEM_ENTRY_FUNCTIONS or func.startswith("_"):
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
    ) -> None:
        self.session = session
        self.source = source
        self.scopes = scopes
        self.source_name = source_name
        self.evaluator = ExpressionEvaluator(session)
        self._by_depth: dict[int, tuple[str, list[FrameVar]]] = {}
        self._addresses: dict[int, dict[tuple[str, str], str]] = {}
        """Per depth: ``(function, variable) -> &variable`` for address-taken locals."""

    def collect(self, location: StopLocation) -> FrameSnapshot:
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
        return FrameSnapshot(tuple(stack), tuple(self._merge(depth, leaf)), callers)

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

    def _merge(self, depth: int, leaf: list[FrameVar]) -> list[FrameVar]:
        merged = list(leaf)
        seen_names = {v.name for v in leaf}
        seen_addrs = {a for v in leaf if (a := extract_hex_address(v.value))}
        for caller_depth in range(depth - 1, -1, -1):
            entry = self._by_depth.get(caller_depth)
            if entry is None:
                continue
            caller, variables = entry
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
