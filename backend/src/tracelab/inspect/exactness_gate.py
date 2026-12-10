"""The hidden-roots gate: where pointers may live that no leak scan reads.

The allocator journal makes the ledger's accounting exact whatever runs unseen
(``over`` mode, callbacks, one-line loops), so no source line can make it inexact
any more. Reachability is another matter: the scan reads the stopped thread's
frames, the globals and the heap. Before a line is stepped over,
:meth:`ExactnessGate.check` looks for pointers about to move out of its sight.

Pinned blocks (:meth:`HeapLedger.pin`): a value handed to a library call outside
:data:`NEVER_RETAINS` (``putenv(s)``, ``setvbuf(f, buf, …)``, ``tsearch(key, …)``)
may be kept by the library, so every tracked block it points into is a root from
then on. A computed argument (``tsearch(strdup(k), …)``) has no name to read: every
block allocated until the line's frame resumes is pinned (:meth:`settle`).

Hidden roots (:meth:`HeapLedger.hide_roots`, sticky ``inconclusive``):

* a line starting a thread (``pthread_create``, ``thrd_create``): the other thread's
  stack is never inspected (the engine backs this up with GDB's ``=thread-created``
  for spawns no stepped line shows);
* user code that may hand memory to such a library while no stop sees it: a helper
  stepped over in ``over`` mode, a callback handed to a library, or a call through an
  expression, when it may reach a retaining library call;
* the source declares thread-local variables, from the first step.
"""

from __future__ import annotations

import re

from tracelab.analysis.c_lexicon import CALL_SITE_RE, IDENT
from tracelab.analysis.heap_effects import (
    THREAD_SPAWNING_CALLS,
    RetainedArgument,
    count_calls,
    declares_thread_locals,
    library_calls,
    retained_by_library,
    retaining_functions,
)
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.heap.address_space import is_null_or_invalid_address
from tracelab.inspect.classifier import display_name
from tracelab.inspect.context import Inspectors
from tracelab.inspect.frame_values import known_values
from tracelab.inspect.leak_evidence import block_index, live_blocks, scalar_word

_ROOT_RE = re.compile(rf"^[\s&*(]*({IDENT})")


def _dereferences_null(expression: str, leaf: dict[str, FrameVar]) -> bool:
    """``expression`` reads through a frame pointer that is NULL or invalid."""
    match = _ROOT_RE.match(expression)
    if match is None or match.group(1) == expression:
        return False
    var = leaf.get(match.group(1))
    if var is None or var.value is None or "*" not in var.type:
        return False
    word = scalar_word(var.value)
    return word is None or is_null_or_invalid_address(hex(word))


class ExactnessGate:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        source = ins.source
        self._users = source.defined_functions
        self._spawners = THREAD_SPAWNING_CALLS - self._users
        self._retaining: frozenset[str] | None = None
        self._pending: tuple[str, int] | None = None
        """``(reason, depth)``: pin what is allocated until the frame at ``depth`` resumes."""
        if declares_thread_locals(source.code_text):
            ins.heap.hide_roots("the program declares thread-local variables")

    @property
    def retaining(self) -> frozenset[str]:
        """User functions that may hand memory to a retaining library (once per session)."""
        if self._retaining is None:
            source = self.ins.source
            self._retaining = retaining_functions({f: source.function_body(f) for f in self._users})
        return self._retaining

    def check(self, line: int, frame: FrameSnapshot) -> None:
        """Before ``line`` is stepped over: hide roots or pin what it may hand away."""
        heap = self.ins.heap
        statement = self.ins.source.statement_text(line)
        for callee in sorted(self._spawners):
            if count_calls(statement, callee):
                heap.hide_roots(f"{callee}() started a thread at line {line}")
                break
        retained = retained_by_library(statement, self._users)
        leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
        unseen = self._unseen_retainer(line, statement, retained, leaf)
        if unseen is not None:
            heap.hide_roots(f"{unseen} may hand memory to a library unseen at line {line}")
        if retained:
            self._pin(line, retained, leaf, len(frame.call_stack))

    def settle(self, frame: FrameSnapshot, allocated: tuple[int, ...]) -> None:
        """After a stop's journal replay: pin the blocks a computed argument may be."""
        if self._pending is None:
            return
        reason, depth = self._pending
        for address in allocated:
            self.ins.heap.pin(hex(address), reason)
        if len(frame.call_stack) <= depth:
            self._pending = None

    def _unseen_retainer(
        self,
        line: int,
        statement: str,
        retained: tuple[RetainedArgument, ...],
        leaf: dict[str, FrameVar],
    ) -> str | None:
        """User code the line runs with no stop that may reach a retaining library call."""
        if self.ins.trace_mode == "over":
            span = self.ins.source.function_at_line(line)
            header = span.name if span is not None and span.header_line == line else None
            for match in CALL_SITE_RE.finditer(statement):
                name = match.group(1)
                if name != header and name in self._users and name in self.retaining:
                    return f"{name}()"
        for arg in retained:
            if arg.expression in self._users and arg.expression in self.retaining:
                return f"{arg.expression}()"
        handed_pointer = any(
            (var := leaf.get(arg.expression)) is not None and "(*)" in var.type for arg in retained
        )
        through = any(callee == "" for callee, _ in library_calls(statement, self._users))
        if (handed_pointer or through) and self.retaining:
            return "a function pointer"
        return None

    def _pin(
        self,
        line: int,
        retained: tuple[RetainedArgument, ...],
        leaf: dict[str, FrameVar],
        depth: int,
    ) -> None:
        reasons: dict[str, str] = {}
        for arg in retained:
            reason = f"{arg.callee or 'a function pointer'}() may keep it (line {line})"
            if arg.computed:
                if self._pending is None:
                    self._pending = (reason, depth)
                continue
            var = leaf.get(arg.expression)
            if arg.expression in self._users or (var is not None and "(*)" in var.type):
                continue  # a function, never a heap block
            if not _dereferences_null(arg.expression, leaf):
                reasons.setdefault(arg.expression, reason)
        live = live_blocks(self.ins.heap)
        if not reasons or not live:
            return
        index = block_index(live)
        for expression, value in known_values(self.ins, list(reasons), leaf).items():
            word = scalar_word(value)
            hit = index.owner(word) if word is not None else None
            if hit is not None:
                self.ins.heap.pin(live[hit[0]].address, reasons[expression])
