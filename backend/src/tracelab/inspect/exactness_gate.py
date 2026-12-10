"""The hidden-roots gate: where pointers may live that no leak scan reads.

The allocator journal makes the ledger's accounting exact whatever runs unseen
(``over`` mode, callbacks, one-line loops), so no source line can make it inexact
any more. Reachability is another matter: the scan reads the stopped thread's
frames, the globals and the heap. Leak checks therefore report ``inconclusive``
for the rest of the session (:meth:`HeapLedger.hide_roots`, sticky) once

* a line starting a thread (``pthread_create``, ``thrd_create``) is stepped over:
  the other thread's stack is never inspected (the engine backs this up with GDB's
  ``=thread-created`` for spawns no stepped line shows);
* the source declares thread-local variables, from the first step.
"""

from __future__ import annotations

from tracelab.analysis.heap_effects import (
    THREAD_SPAWNING_CALLS,
    count_calls,
    declares_thread_locals,
)
from tracelab.gdb.frames import FrameSnapshot
from tracelab.inspect.context import Inspectors


class ExactnessGate:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        source = ins.source
        self._spawners = THREAD_SPAWNING_CALLS - source.defined_functions
        if declares_thread_locals(source.code_text):
            ins.heap.hide_roots("the program declares thread-local variables")

    def check(self, line: int, frame: FrameSnapshot) -> None:
        """Before ``line`` is stepped over: hide roots when it may start a thread."""
        del frame  # the pinning of library-retained blocks reads it
        text = self.ins.source.clean_line(line)
        for callee in sorted(self._spawners):
            if count_calls(text, callee):
                self.ins.heap.hide_roots(f"{callee}() started a thread at line {line}")
                return
