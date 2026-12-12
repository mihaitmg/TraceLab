"""Declaration lines of a function's local symbols, read from DWARF via GDB's Python API.

Read through the GDB extension's ``-tracelab-symbols`` (legacy: a console ``python exec``).
Used as the fallback of the scope filter for variables the source parser could
not attribute (macro-generated declarations, unusual syntax). The query walks
the lexical blocks of the *selected* frame, which is always frame 0, so it only
answers for the function the program is currently stopped in.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from tracelab.gdb.extension import ExtensionCommandError
from tracelab.gdb.session import GdbSession

_MARKER = "__TRACELAB_SYMS__"
_SCRIPT = (
    "import gdb, json\n"
    "f = gdb.selected_frame()\n"
    "b = f.block()\n"
    "out = {'__func__': f.name()}\n"
    "while b is not None and not b.is_global and not b.is_static:\n"
    "    for s in b:\n"
    "        if (s.is_variable or s.is_argument) and s.name not in out:\n"
    "            out[s.name] = [int(s.line or 0), bool(s.is_argument)]\n"
    "    if b.function:\n"
    "        break\n"
    "    b = b.superblock\n"
    f"print({_MARKER!r} + json.dumps(out))\n"
)


class DwarfSymbolLines:
    """Callable ``func -> {symbol: (decl_line, is_argument)}`` for the scope filter."""

    def __init__(self, session: GdbSession, *, extension_reads: bool = True) -> None:
        self.session = session
        self.extension_reads = extension_reads

    def __call__(self, func: str) -> Mapping[str, tuple[int, bool]]:
        if self.extension_reads:
            try:
                frame_func, symbols = self.session.extension.symbols()
            except ExtensionCommandError as exc:  # GDB's ^error: no answer, not a failure
                raise LookupError(str(exc)) from exc
            if frame_func != func:
                raise LookupError(f"frame 0 is not {func}")
            return symbols
        command = f"python exec({json.dumps(_SCRIPT)})"
        for chunk in self.session.console(command):
            if _MARKER not in chunk:
                continue
            try:
                raw = json.loads(chunk.split(_MARKER, 1)[1].strip().splitlines()[0])
            except (ValueError, IndexError) as exc:
                raise LookupError("malformed DWARF symbol output") from exc
            if not isinstance(raw, dict):
                break
            if raw.pop("__func__", None) != func:
                raise LookupError(f"frame 0 is not {func}")
            return {
                str(name): (int(pair[0]), bool(pair[1]))
                for name, pair in raw.items()
                if isinstance(pair, list) and len(pair) == 2
            }
        raise LookupError("no DWARF symbol output")
