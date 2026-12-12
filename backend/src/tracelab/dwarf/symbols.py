"""Declaration lines of a function's local symbols, read from DWARF in GDB.

Read through the GDB extension's ``-tracelab-symbols``. Used as the fallback of the
scope filter for variables the source parser could not attribute (macro-generated
declarations, unusual syntax). The query walks the lexical blocks of frame 0, so it
only answers for the function the program is currently stopped in.
"""

from __future__ import annotations

from collections.abc import Mapping

from tracelab.gdb.extension import ExtensionCommandError
from tracelab.gdb.session import GdbSession


class DwarfSymbolLines:
    """Callable ``func -> {symbol: (decl_line, is_argument)}`` for the scope filter."""

    def __init__(self, session: GdbSession) -> None:
        self.session = session

    def __call__(self, func: str) -> Mapping[str, tuple[int, bool]]:
        try:
            frame_func, symbols = self.session.extension.symbols()
        except ExtensionCommandError as exc:  # GDB's ^error: no answer, not a failure
            raise LookupError(str(exc)) from exc
        if frame_func != func:
            raise LookupError(f"frame 0 is not {func}")
        return symbols
