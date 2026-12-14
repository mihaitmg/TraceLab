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
  expression, when it may reach a retaining library call (in unseen code, any call
  through a pointer may be one: ``ops.put = putenv``);
* the source declares thread-local variables, from the first step.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from functools import cached_property

from tracelab.analysis.c_lexicon import CALL_SITE_RE, IDENT, LOOP_KEYWORD_RE
from tracelab.analysis.heap_effects import (
    THREAD_SPAWNING_CALLS,
    count_calls,
    declares_thread_locals,
    handed_names,
    library_calls,
    released_through_address,
    retained_by_library,
    retaining_functions,
    transparent_macros,
)
from tracelab.analysis.memory_access import analyze_line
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


def _loop_sets_what_it_hands(statement: str, named: dict[str, str]) -> bool:
    """A one-line loop hands a library values that depend on names it assigns
    (``for (int i = 0; i < n; i++) putenv(a[i]);``): no stop sees any of them."""
    if not LOOP_KEYWORD_RE.search(statement):
        return False
    assigned = analyze_line(statement).assigned
    return any(assigned.intersection(re.findall(IDENT, e)) for e in named)


class ExactnessGate:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        source = ins.source
        self._users = source.defined_functions
        self._skipped = self._users | transparent_macros(source.function_macros, self._users)
        """Names whose calls are no library calls: user functions and transparent macros."""
        self._spawners = THREAD_SPAWNING_CALLS - self._users
        self._bodies = {f: source.function_body(f) for f in self._users}
        self._pending: tuple[str, int] | None = None
        """``(reason, depth)``: pin what is allocated until the frame at ``depth`` resumes."""
        self._recheck: tuple[dict[str, str], tuple[str, ...]] | None = None
        """Values handed to a library, read again once their frame resumes."""
        if declares_thread_locals(source.code_text):
            ins.heap.hide_roots("the program declares thread-local variables")

    @cached_property
    def retaining(self) -> frozenset[str]:
        """User functions that may hand memory to a retaining library they name."""
        return retaining_functions(self._bodies, self._skipped - self._users)

    @cached_property
    def retaining_unseen(self) -> frozenset[str]:
        """User functions that may do so while no stop sees them: there, a call through a
        pointer may be the library call itself."""
        return retaining_functions(self._bodies, self._skipped - self._users, through_pointers=True)

    def ran_unseen(self, lines: Collection[int], when: str) -> None:
        """Retention lines that ran natively outside a recording window (``when``:
        "before the window" or "after the window"): what they handed a library is
        unknown, so leak verdicts end (a reallocation through an address also ends
        exactness)."""
        heap = self.ins.heap
        for line in sorted(lines):
            if released_through_address(self.ins.source.statement_text(line), self._skipped):
                heap.mark_inexact(
                    f"a library may reallocate memory out of sight on line {line} {when}"
                )
            heap.hide_roots(f"a library may retain memory handed to it on line {line} {when}")

    def check(self, line: int, frame: FrameSnapshot) -> None:
        """Before ``line`` is stepped over: hide roots or pin what it may hand away."""
        heap = self.ins.heap
        statement = self.ins.source.statement_text(line)
        for callee in sorted(self._spawners):
            if count_calls(statement, callee):
                heap.hide_roots(f"{callee}() started a thread at line {line}")
                break
        retained = retained_by_library(statement, self._skipped)
        leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
        unseen = self._unseen_retainer(line, statement, leaf)
        if unseen is not None:
            heap.hide_roots(f"{unseen} may hand memory to a library unseen at line {line}")
        released = released_through_address(statement, self._skipped)
        if not (retained or released):
            return
        depth = len(frame.call_stack)
        named: dict[str, str] = {}
        for arg in retained:
            reason = f"{arg.callee or 'a function pointer'}() may keep it (line {line})"
            var = leaf.get(arg.expression)
            if arg.computed:
                if self._pending is None:
                    self._pending = (reason, depth)
            elif arg.expression not in self._users and not self._is_function_pointer(var):
                named.setdefault(arg.expression, reason)  # a function is no heap block
        if named and _loop_sets_what_it_hands(statement, named):
            heap.hide_roots(f"a one-line loop hands a library values no stop shows at line {line}")
        self._resolve(line, named, released, leaf)
        if named:  # values the line itself computes are only in the frame once it ran
            self._recheck = (named, frame.call_stack)

    def settle(
        self, frame: FrameSnapshot, allocated: Sequence[int], returned: Sequence[str] = ()
    ) -> None:
        """After a stop's journal replay: pin what the last gated line handed a library.

        Named values are read again once their frame resumes (``s = strdup(x); putenv(s);``
        holds the block only after the line ran). A computed argument may be any block
        allocated, or returned by a user callee, until then.
        """
        if self._recheck is not None:
            named, stack = self._recheck
            if frame.call_stack == stack:
                leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
                self._resolve(0, named, (), leaf)
            if len(frame.call_stack) <= len(stack):
                self._recheck = None
        if self._pending is None:
            return
        reason, depth = self._pending
        heap = self.ins.heap
        for address in allocated:
            heap.pin(hex(address), reason)
        words = [w for v in returned if (w := scalar_word(v)) is not None]
        live = live_blocks(heap) if words else {}
        index = block_index(live)
        for word in words:
            if (hit := index.owner(word)) is not None:
                heap.pin(live[hit[0]].address, reason)
        if len(frame.call_stack) <= depth:
            self._pending = None

    def _unseen_retainer(
        self,
        line: int,
        statement: str,
        leaf: dict[str, FrameVar],
    ) -> str | None:
        """User code the line runs with no stop that may reach a retaining library call."""
        if self.ins.trace_mode == "over":
            span = self.ins.source.function_at_line(line)
            header = span.name if span is not None and span.header_line == line else None
            for match in CALL_SITE_RE.finditer(statement):
                name = match.group(1)
                if name != header and name in self.retaining_unseen:
                    return f"{name}()"
        handed = handed_names(statement, self._skipped)
        for name in handed:
            if name not in leaf and name in self.retaining_unseen:
                return f"{name}()"
            if self.retaining_unseen and self._holds_function(name, leaf):
                return "a function pointer"
        # Stepped over, what it lands in runs unseen, its own calls through pointers too.
        over = self.ins.trace_mode == "over"
        if not (self.retaining_unseen if over else self.retaining):
            return None
        through = any(
            callee == "" or (over and self._holds_function(callee, leaf))
            for callee, _ in library_calls(statement, self._skipped)
        )
        return "a function pointer" if through else None

    def _holds_function(self, name: str, leaf: dict[str, FrameVar]) -> bool:
        """``name`` is a function pointer, of the frame or of the file."""
        if name in leaf:
            return self._is_function_pointer(leaf[name])
        return name in self.ins.source.file_scope_names and self.ins.types.names_function_pointer(
            name
        )

    def _is_function_pointer(self, var: FrameVar | None) -> bool:
        return var is not None and self.ins.types.is_function_pointer(var.type)

    def _resolve(
        self,
        line: int,
        named: dict[str, str],
        released: tuple[str, ...],
        leaf: dict[str, FrameVar],
    ) -> None:
        """Pin the blocks ``named`` values point into (expression -> reason); a tracked block
        handed by address to a call that may reallocate it inside libc (``released``)
        ends exactness."""
        reasons = {e: r for e, r in named.items() if not _dereferences_null(e, leaf)}
        moved = [e for e in released if not _dereferences_null(e, leaf)]
        live = live_blocks(self.ins.heap)
        if not (reasons or moved) or not live:
            return
        index = block_index(live)
        values = known_values(self.ins, list(dict.fromkeys([*reasons, *moved])), leaf)
        for expression, value in values.items():
            word = scalar_word(value)
            hit = index.owner(word) if word is not None else None
            if hit is None:
                continue
            if expression in moved:
                self.ins.heap.mark_inexact(
                    f"a library may reallocate {expression} out of sight at line {line}"
                )
            if expression in reasons:
                self.ins.heap.pin(live[hit[0]].address, reasons[expression])
