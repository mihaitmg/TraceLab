"""The heap ledger's exactness gate: lines that may free or move blocks out of sight.

Before the program steps over a line, :meth:`ExactnessGate.check` asks whether that
line can release a block the trace will not observe. If it can, the ledger stops
claiming exactness for the rest of the session (the first reason is kept), so no leak
is ever reported from a missed ``free``:

* ``over`` mode steps over a user call;
* a call through an expression (``(*fp)(p)``);
* a ``realloc`` / ``reallocarray`` or ``free`` call the capture does not recognise;
* allocator calls inside a loop on one line (``for (...) free(rows[i]);``);
* a callback that may free, handed to library code that runs it unseen
  (``tdestroy(root, release)``, ``pthread_create(&t, NULL, worker, arg)``,
  ``tdestroy(root, free)``), or a function pointer variable handed to it;
* ``&p`` of a non-scalar handed to a library call that may replace the pointer
  (``getline(&line, &cap, f)``).
"""

from __future__ import annotations

from tracelab.analysis.c_lexicon import PRIMITIVE_TYPES
from tracelab.analysis.heap_effects import (
    NEVER_RELEASES,
    RELEASING_CALLS,
    calls_through_expression,
    count_calls,
    handed_to_untraced_calls,
    releasing_functions,
    repeats_heap_calls,
)
from tracelab.analysis.memory_access import analyze_line
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.inspect.classifier import display_name
from tracelab.inspect.context import Inspectors

_QUALIFIERS = ("const ", "volatile ", "static ", "register ")


def _is_scalar(var: FrameVar | None) -> bool:
    """A variable whose type holds no pointer: an unknown variable never is."""
    if var is None:
        return False
    spelled = var.type.strip()
    for qualifier in _QUALIFIERS:
        spelled = spelled.replace(qualifier, "")
    return spelled.strip() in PRIMITIVE_TYPES


def _is_function_pointer(var: FrameVar | None) -> bool:
    return var is not None and "(*)" in var.type


class ExactnessGate:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._releasing: frozenset[str] | None = None

    @property
    def releasing(self) -> frozenset[str]:
        """User functions that may free or move a block (computed once per session)."""
        if self._releasing is None:
            source = self.ins.source
            bodies = {f: source.function_body(f) for f in source.defined_functions}
            self._releasing = releasing_functions(bodies)
        return self._releasing

    def captures_allocations(self, line: int) -> bool:
        """``line``'s allocations run once: their sizes and results can be captured."""
        return not repeats_heap_calls(self.ins.source.clean_line(line))

    def check(self, line: int, frame: FrameSnapshot) -> None:
        """Mark the ledger inexact when stepping over ``line`` may release blocks unseen."""
        reason = self._reason(line, frame)
        if reason is not None:
            self.ins.heap.mark_inexact(f"{reason} at line {line}")

    def _reason(self, line: int, frame: FrameSnapshot) -> str | None:
        ins = self.ins
        text = ins.source.clean_line(line)
        if ins.trace_mode == "over" and ins.source.has_user_call(line):
            return "over mode stepped over a user call"
        if calls_through_expression(text):
            return "call through an expression"
        if repeats_heap_calls(text):
            return "allocator calls run in a loop on one line"
        seen = sum(1 for a in analyze_line(text).allocations if a.kind == "realloc")
        if count_calls(text, "realloc") + count_calls(text, "reallocarray") > seen:
            return "realloc result not captured"
        if count_calls(text, "free") > len(ins.source.free_exprs(line)):
            return "free() argument not recognised"
        leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
        handed_values = handed_to_untraced_calls(text, ins.source.defined_functions)
        for handed in handed_values:
            if handed.name in RELEASING_CALLS or handed.name in self.releasing:
                return f"{handed.callee}() may run {handed.name} unseen"
        for handed in handed_values:
            callee = handed.callee
            if callee in NEVER_RELEASES:
                continue
            var = leaf.get(handed.name)
            if handed.address_of and not _is_scalar(var):
                return f"{callee}() may replace the pointer in &{handed.name}"
            if not handed.address_of and _is_function_pointer(var):
                return f"{callee}() may run the function in {handed.name} unseen"
        return None
