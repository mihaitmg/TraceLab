"""User call stack and scope-filtered frame variables, without leaving frame 0.

Only the leaf frame is queried (``-stack-list-variables`` on the selected frame).
Caller frames are served from a depth-keyed cache captured while each caller was
itself the leaf; selecting another frame with ``--frame N`` is never done because
it would retarget subsequent ``-exec-next`` / ``-exec-finish`` commands.

When a caller variable is shadowed by a leaf variable of the same name but holds
a different pointer, it is kept under the qualified name ``fn#depth:var`` so the
pointer graph still sees the reference.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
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
class FrameSnapshot:
    call_stack: tuple[str, ...]
    variables: tuple[FrameVar, ...]

    @property
    def depth(self) -> int:
        return max(0, len(self.call_stack) - 1)


def user_call_stack(raw_frames: list[Any], source_name: str) -> list[str]:
    """Outermost-first user functions from a ``-stack-list-frames`` payload."""
    stack: list[str] = []
    for entry in reversed(raw_frames):
        frame = entry.get("frame", entry) if isinstance(entry, dict) else {}
        func = str(frame.get("func") or "")
        file_raw = str(frame.get("file") or frame.get("fullname") or "")
        if not func or func in SYSTEM_ENTRY_FUNCTIONS or func.startswith("_"):
            continue
        if file_raw and Path(file_raw).name == source_name:
            stack.append(func)
    return stack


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
        self._by_depth: dict[int, tuple[str, list[FrameVar]]] = {}

    def collect(self, location: StopLocation) -> FrameSnapshot:
        frames_reply, vars_reply = self.session.commands(
            ["-stack-list-frames", "-stack-list-variables --simple-values"]
        )
        raw_frames = frames_reply.payload.get("stack", []) if frames_reply.ok else []
        stack = user_call_stack(
            raw_frames if isinstance(raw_frames, list) else [], self.source_name
        )
        if not stack:
            stack = [location.func]
        depth = len(stack) - 1

        self.scopes.sync_call_stack(stack)
        for stale in [d for d in self._by_depth if d >= depth]:
            del self._by_depth[stale]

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
        return FrameSnapshot(tuple(stack), tuple(self._merge(depth, leaf)))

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
