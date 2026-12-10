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


# ----------------------------------------------------------------- crawl
_AGGREGATE_CODES = frozenset({gdb.TYPE_CODE_STRUCT, gdb.TYPE_CODE_UNION})
_INTEGER_CODES = frozenset(
    getattr(gdb, name)
    for name in ("TYPE_CODE_INT", "TYPE_CODE_BOOL", "TYPE_CODE_CHAR", "TYPE_CODE_ENUM")
    if hasattr(gdb, name)
)
_CHAR_CODES = frozenset({gdb.TYPE_CODE_CHAR, gdb.TYPE_CODE_INT})


def _int_list_arg(args: dict[str, Any], key: str) -> list[int]:
    value = args.get(key)
    if not isinstance(value, list) or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in value
    ):
        raise gdb.GdbError(f"argument {key!r} must be a list of integers")
    return value


def _roots_arg(args: dict[str, Any]) -> list[tuple[int, str, str]]:
    raw = args.get("roots")
    roots: list[tuple[int, str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if (
                isinstance(item, list)
                and len(item) == 3
                and isinstance(item[0], int)
                and not isinstance(item[0], bool)
                and isinstance(item[1], str)
                and isinstance(item[2], str)
            ):
                roots.append((item[0], item[1], item[2]))
                continue
            raise gdb.GdbError("argument 'roots' must hold [address, type, owner] triples")
        return roots
    raise gdb.GdbError("argument 'roots' must be a list")


def _field_kind(ftype: gdb.Type) -> str:
    code = ftype.strip_typedefs().code
    if code == gdb.TYPE_CODE_PTR:
        return "pointer"
    if code in _INTEGER_CODES:
        return "int"
    if code == gdb.TYPE_CODE_FLT:
        return "float"
    if code == gdb.TYPE_CODE_ARRAY:
        element = ftype.strip_typedefs().target().strip_typedefs()
        return "char_array" if element.code in _CHAR_CODES and element.sizeof == 1 else "array"
    if code == gdb.TYPE_CODE_STRUCT:
        return "struct"
    if code == gdb.TYPE_CODE_UNION:
        return "union"
    return "other"


class _Crawl(gdb.MICommand):
    """``-tracelab-crawl {"roots", "skip", "max_nodes", "low_guard"}``: struct closure.

    Breadth-first from ``roots`` (``[address, type name, owner]``), following only
    pointer fields whose target is a struct or union. An address in ``skip`` (released
    memory) or below ``low_guard`` is reported as a field's target but never read; each
    address is read once; at most ``max_nodes`` blocks are read (``truncated`` says more
    were queued). A block whose type is unknown or whose memory cannot be read is
    ``readable: false`` and does not stop the others. Field texts are GDB's own value
    formatting, exactly as a whole-struct print shows them.
    """

    def __init__(self) -> None:
        super().__init__("-tracelab-crawl")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        args = _arguments(arguments)
        roots = _roots_arg(args)
        skip = frozenset(_int_list_arg(args, "skip"))
        max_nodes = _int_arg(args, "max_nodes")
        low_guard = _int_arg(args, "low_guard")
        types: dict[str, gdb.Type | None] = {}
        queue: list[tuple[int, str, str]] = []
        queued: set[int] = set()
        for address, type_name, owner in roots:
            if address not in queued and address not in skip and address >= low_guard:
                queued.add(address)
                queue.append((address, type_name, owner))
        blocks: list[dict[str, Any]] = []
        head = 0
        while head < len(queue) and len(blocks) < max_nodes:
            address, type_name, owner = queue[head]
            head += 1
            block = _read_block(address, type_name, owner, types)
            blocks.append(block)
            for item in block["fields"]:
                target = item["target"]
                if (
                    item["target_type"] is None
                    or target is None
                    or target < low_guard
                    or target in skip
                    or target in queued
                ):
                    continue
                queued.add(target)
                queue.append((target, item["target_type"], f"{owner}->{item['name']}"))
        return _reply({"blocks": blocks, "truncated": head < len(queue)})


def _lookup(type_name: str, types: dict[str, gdb.Type | None]) -> gdb.Type | None:
    if type_name not in types:
        try:
            types[type_name] = gdb.lookup_type(type_name)
        except gdb.error:
            types[type_name] = None
    return types[type_name]


def _read_block(
    address: int, type_name: str, owner: str, types: dict[str, gdb.Type | None]
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "address": address,
        "struct_type": type_name,
        "owner": owner,
        "readable": False,
        "fields": [],
    }
    vtype = _lookup(type_name, types)
    if vtype is None or vtype.strip_typedefs().code not in _AGGREGATE_CODES:
        return block
    try:
        value = gdb.Value(address).cast(vtype.pointer()).dereference()
        value.fetch_lazy()
        fields = [_read_field(value, item) for item in vtype.strip_typedefs().fields()]
    except gdb.error:  # gdb.MemoryError included: this block only
        return block
    block["readable"] = True
    block["fields"] = fields
    return block


def _read_field(value: gdb.Value, item: gdb.Field) -> dict[str, Any]:
    member = value[item.name] if item.name else value[item]
    ftype = member.type
    kind = _field_kind(ftype)
    target: int | None = None
    target_type: str | None = None
    if kind == "pointer":
        target = int(member)
        pointee = ftype.strip_typedefs().target()
        if pointee.strip_typedefs().code in _AGGREGATE_CODES:
            target_type = str(pointee)
    return {
        "name": item.name or "",
        "kind": kind,
        "text": member.format_string(pretty_structs=False, pretty_arrays=False),
        "target": target,
        "target_type": target_type,
    }


_Hello()
_Frames()
_Symbols()
_Crawl()
