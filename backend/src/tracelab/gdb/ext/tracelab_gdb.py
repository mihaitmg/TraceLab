"""TraceLab's in-GDB extension: read-only MI commands answering with one JSON string.

GDB ``source``s this file at session start (auto-load stays off). Each command is a
``gdb.MICommand`` replying ``^done,json="<JSON>"``; the backend's transport decodes that
string directly. The extension only reads typed memory and frames: it never evaluates
text, never selects a frame (the backend's frame-0 invariant) and never resumes the
inferior. Every command is bounded so untrusted program data cannot make it loop.

Stdlib and ``gdb`` only; runs on GDB >= 13 with Python >= 3.10.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

import gdb

PROTOCOL = 1

# The symbol classes ``-stack-list-variables`` lists (GDB's ``list_args_or_locals``).
_LISTED_CLASSES = frozenset(
    getattr(gdb, name)
    for name in (
        "SYMBOL_LOC_ARG",
        "SYMBOL_LOC_REF_ARG",
        "SYMBOL_LOC_REGPARM_ADDR",
        "SYMBOL_LOC_LOCAL",
        "SYMBOL_LOC_STATIC",
        "SYMBOL_LOC_REGISTER",
        "SYMBOL_LOC_COMPUTED",
    )
    if hasattr(gdb, name)
)
_COMPOUND_CODES = frozenset({gdb.TYPE_CODE_ARRAY, gdb.TYPE_CODE_STRUCT, gdb.TYPE_CODE_UNION})
_REFERENCE_CODES = frozenset(
    getattr(gdb, name) for name in ("TYPE_CODE_REF", "TYPE_CODE_RVALUE_REF") if hasattr(gdb, name)
)


def _reply(payload: object) -> dict[str, object]:
    return {"json": json.dumps(payload, ensure_ascii=True, separators=(",", ":"))}


def _arguments(argv: list[str]) -> dict[str, Any]:
    """The command's single JSON-object argument."""
    if len(argv) != 1:
        raise gdb.GdbError("expected one JSON argument")
    try:
        parsed = json.loads(argv[0])
    except ValueError as exc:
        raise gdb.GdbError(f"malformed JSON argument: {exc}") from None
    if not isinstance(parsed, dict):
        raise gdb.GdbError("the JSON argument must be an object")
    return parsed


def _int_arg(args: dict[str, Any], key: str) -> int:
    value = args.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise gdb.GdbError(f"argument {key!r} must be a non-negative integer")
    return value


def _str_arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise gdb.GdbError(f"argument {key!r} must be a string")
    return value


# ----------------------------------------------------------------- frames
def _is_simple(vtype: gdb.Type) -> bool:
    """``--simple-values``: everything but arrays, structs and unions (through typedefs)."""
    stripped = vtype.strip_typedefs()
    if stripped.code in _REFERENCE_CODES:
        stripped = stripped.target().strip_typedefs()
    return stripped.code not in _COMPOUND_CODES


def _variable(frame: gdb.Frame, symbol: gdb.Symbol, block: gdb.Block) -> dict[str, Any]:
    value: str | None = None
    if symbol.type is None or _is_simple(symbol.type):
        try:
            # An argument is read through its name in its block, like MI (the callee's
            # copy of a by-reference argument, where a compiler emits both).
            read = (
                frame.read_var(symbol.name, block)
                if symbol.is_argument
                else frame.read_var(symbol, block)
            )
            value = read.format_string(pretty_structs=False, pretty_arrays=False)
        except gdb.error as exc:
            value = f"<error reading variable: {exc}>"
    return {
        "name": symbol.print_name,
        "type": str(symbol.type),
        "value": value,
        "is_argument": bool(symbol.is_argument),
        "decl_line": int(symbol.line or 0),
    }


def _frame_variables(frame: gdb.Frame) -> list[dict[str, Any]]:
    """Arguments and locals of ``frame`` in ``-stack-list-variables`` order.

    Innermost block first, outward to the function block; a shadowed name is listed
    once per declaration, each read through its own symbol.
    """
    try:
        block: gdb.Block | None = frame.block()
    except gdb.error:
        return []
    out: list[dict[str, Any]] = []
    while block is not None:
        for symbol in block:
            if symbol.addr_class in _LISTED_CLASSES:
                out.append(_variable(frame, symbol, block))
        if block.function is not None:
            break
        block = block.superblock
    return out


def _frame_file(frame: gdb.Frame) -> tuple[str, str, int]:
    sal = frame.find_sal()
    symtab: gdb.Symtab | None = sal.symtab  # None for a frame without line info
    if symtab is None:
        return "", "", 0
    return symtab.filename, symtab.fullname(), int(sal.line or 0)


def _pointer_size() -> int:
    return int(gdb.lookup_type("void").pointer().sizeof)


class _Hello(gdb.MICommand):
    """``-tracelab-hello``: the protocol number and the target's word layout."""

    def __init__(self) -> None:
        super().__init__("-tracelab-hello")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        info: dict[str, Any] = {
            "protocol": PROTOCOL,
            "gdb_version": str(gdb.VERSION),
            "python_version": ".".join(str(part) for part in sys.version_info[:3]),
            "pointer_size": _pointer_size(),
            "little_endian": sys.byteorder == "little",
        }
        return _reply(info)


class _Frames(gdb.MICommand):
    """``-tracelab-frames {"source", "max_frames"}``: every user frame, leaf first.

    A user frame is one whose source file's base name is ``source``. At most
    ``max_frames`` frames (of any kind) are walked; ``truncated`` says the walk stopped
    there. Frames are read in place: no frame is ever selected.
    """

    def __init__(self) -> None:
        super().__init__("-tracelab-frames")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        args = _arguments(arguments)
        source = _str_arg(args, "source")
        max_frames = _int_arg(args, "max_frames")
        frames: list[dict[str, Any]] = []
        truncated = False
        frame: gdb.Frame | None = gdb.newest_frame()
        level = 0
        while frame is not None:
            if level >= max_frames:
                truncated = True
                break
            filename, fullname, line = _frame_file(frame)
            if filename and os.path.basename(filename) == source:
                frames.append(
                    {
                        "level": level,
                        "func": frame.name() or "",
                        "file": filename,
                        "fullname": fullname,
                        "line": line,
                        "variables": _frame_variables(frame),
                    }
                )
            try:
                frame = frame.older()
            except gdb.error:
                break  # an unwinder failure ends the stack, as in a backtrace
            level += 1
        return _reply({"frames": frames, "truncated": truncated})


class _Symbols(gdb.MICommand):
    """``-tracelab-symbols``: frame 0's function and its locals' declaration lines.

    Innermost binding first: ``{name: [decl_line, is_argument]}``, for the scope filter's
    DWARF fallback. Reads the newest frame, which is always the selected one.
    """

    def __init__(self) -> None:
        super().__init__("-tracelab-symbols")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        frame = gdb.newest_frame()
        symbols: dict[str, list[Any]] = {}
        try:
            block: gdb.Block | None = frame.block()
        except gdb.error:
            block = None
        while block is not None and not block.is_global and not block.is_static:
            for symbol in block:
                if (symbol.is_variable or symbol.is_argument) and symbol.name not in symbols:
                    symbols[symbol.name] = [int(symbol.line or 0), bool(symbol.is_argument)]
            if block.function is not None:
                break
            block = block.superblock
        return _reply({"function": frame.name() or "", "symbols": symbols})


_Hello()
_Frames()
_Symbols()
