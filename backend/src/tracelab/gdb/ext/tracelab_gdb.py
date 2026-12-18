"""TraceLab's in-GDB extension: MI commands answering with one JSON string.

GDB ``source``s this file at session start (auto-load stays off). Each command is a
``gdb.MICommand`` replying ``^done,json="<JSON>"``; the backend's transport decodes that
string directly. The extension reads typed memory and frames; its one write is the
journal spill, which zeroes a spilled lap's records and resets the header's ``reserved``,
``laps`` and ``lost`` words. It never evaluates text, never selects a frame (the
backend's frame-0 invariant) and never resumes the inferior. Every command is bounded
so untrusted program data cannot make it loop.

Stdlib and ``gdb`` only; runs on GDB >= 13 with Python >= 3.10.
"""

from __future__ import annotations

import base64
import json
import os
import struct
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
    except RuntimeError:  # "Cannot locate block for frame." (gdb.error is a subclass)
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
        except RuntimeError:  # "Cannot locate block for frame." (gdb.error is a subclass)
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
_WIDE_CHAR_TYPEDEFS = frozenset({"wchar_t", "char16_t", "char32_t"})
"""Integer typedefs GDB prints as characters (``65 L'A'``), even in C."""
_ADDRESS_ONLY_POINTEES = frozenset(
    getattr(gdb, name)
    for name in (
        "TYPE_CODE_STRUCT",
        "TYPE_CODE_UNION",
        "TYPE_CODE_VOID",
        "TYPE_CODE_PTR",
        "TYPE_CODE_FLT",
        "TYPE_CODE_ARRAY",
    )
    if hasattr(gdb, name)
)
"""Pointee kinds whose pointers GDB prints as the bare address (``print symbol off``)."""
_BYTE_ORDER = "<" if sys.byteorder == "little" else ">"
_WORD_FORMATS = {2: "h", 4: "i", 8: "q"}


def _int_arg_list(args: dict[str, Any], key: str) -> list[int]:
    value = args.get(key)
    if not isinstance(value, list) or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in value
    ):
        raise gdb.GdbError(f"argument {key!r} must be a list of integers")
    return value


def _roots_arg(args: dict[str, Any]) -> list[tuple[int, str]]:
    raw = args.get("roots")
    if not isinstance(raw, list):
        raise gdb.GdbError("argument 'roots' must be a list")
    roots: list[tuple[int, str]] = []
    for item in raw:
        if not (
            isinstance(item, list)
            and len(item) == 2
            and isinstance(item[0], int)
            and not isinstance(item[0], bool)
            and isinstance(item[1], str)
        ):
            raise gdb.GdbError("argument 'roots' must hold [address, type] pairs")
        roots.append((item[0], item[1]))
    return roots


def _is_wide_char(vtype: gdb.Type) -> bool:
    current: gdb.Type | None = vtype
    while current is not None and current.code == gdb.TYPE_CODE_TYPEDEF:
        if current.name in _WIDE_CHAR_TYPEDEFS:
            return True
        current = current.target()
    return False


def _plain_int(vtype: gdb.Type) -> bool:
    """An integer GDB prints as bare decimal: wider than a byte, not a character type."""
    stripped = vtype.strip_typedefs()
    return (
        stripped.code == gdb.TYPE_CODE_INT
        and stripped.sizeof in _WORD_FORMATS
        and not _is_wide_char(vtype)
    )


class _Member:
    """How one member of a struct layout is read."""

    __slots__ = ("field", "offset", "pointer", "target_type", "unpack")

    def __init__(self, item: gdb.Field) -> None:
        self.field = item
        self.unpack: struct.Struct | None = None
        """Set when the member is decoded straight from the block's bytes."""
        self.offset = (item.bitpos or 0) // 8
        self.pointer = False
        self.target_type: str | None = None
        """The pointee's type name when the crawl follows this member."""
        ftype = item.type
        if ftype is None or item.bitpos is None or item.bitsize or item.bitpos % 8:
            return  # a bitfield (or a static member): GDB formats it
        stripped = ftype.strip_typedefs()
        if stripped.code == gdb.TYPE_CODE_PTR:
            pointee = stripped.target()
            code = pointee.strip_typedefs().code
            if code in _AGGREGATE_CODES:  # by its unqualified name: lookup_type has no const
                self.target_type = str(pointee.unqualified())
            if stripped.sizeof in _WORD_FORMATS and (
                code in _ADDRESS_ONLY_POINTEES or _plain_int(pointee)
            ):
                self.unpack = struct.Struct(_BYTE_ORDER + _WORD_FORMATS[stripped.sizeof].upper())
                self.pointer = True
        elif _plain_int(ftype):
            fmt = _WORD_FORMATS[stripped.sizeof]
            self.unpack = struct.Struct(_BYTE_ORDER + (fmt if stripped.is_signed else fmt.upper()))


class _Layout:
    """A struct or union type's size, member names and per-member readers."""

    __slots__ = ("members", "names", "pointer", "size")

    def __init__(self, vtype: gdb.Type) -> None:
        stripped = vtype.strip_typedefs()
        self.pointer = vtype.pointer()
        self.size = int(stripped.sizeof)
        items = stripped.fields()
        self.names = [item.name or "" for item in items]
        self.members = [_Member(item) for item in items]


_LAYOUTS: dict[str, _Layout | None] = {}
"""Type name -> layout; one binary per GDB session, so types never change."""


def _layout(type_name: str) -> _Layout | None:
    if type_name not in _LAYOUTS:
        try:
            vtype = gdb.lookup_type(type_name)
        except gdb.error:
            _LAYOUTS[type_name] = None
        else:
            code = vtype.strip_typedefs().code
            _LAYOUTS[type_name] = _Layout(vtype) if code in _AGGREGATE_CODES else None
    return _LAYOUTS[type_name]


def _read_texts(
    inferior: gdb.Inferior, address: int, layout: _Layout
) -> tuple[list[str], list[tuple[int, str]]] | None:
    """The members' texts as GDB formats them, and the ``(target, type)`` links to follow.

    ``None`` when the block cannot be read. Plain integers and address-only pointers are
    decoded from one ``read_memory``; any other member is formatted by GDB from the
    block as an lvalue, so address-dependent output (a flexible array member) matches a
    whole-struct print. A GNU empty struct (``struct Empty {};``, or one holding only a
    zero-length array) has no bytes to read: ``read_memory`` refuses a zero count.
    """
    try:
        raw = inferior.read_memory(address, layout.size) if layout.size else b""
    except gdb.error:  # gdb.MemoryError included: this block only
        return None
    texts: list[str] = []
    links: list[tuple[int, str]] = []
    value: gdb.Value | None = None
    for member in layout.members:
        unpack = member.unpack
        if unpack is not None:
            (number,) = unpack.unpack_from(raw, member.offset)
            if member.pointer:
                texts.append(f"0x{number:x}")
                if member.target_type is not None and number:
                    links.append((number, member.target_type))
            else:
                texts.append(str(number))
            continue
        item = member.field
        try:
            # A zero-size block read no bytes: its lvalue is the first access to fail.
            if value is None:
                value = gdb.Value(address).cast(layout.pointer).dereference()
            part = value[item.name] if item.name else value[item]
            texts.append(part.format_string(pretty_structs=False, pretty_arrays=False))
            if member.target_type is not None and (target := int(part)):
                links.append((target, member.target_type))
        except gdb.error:
            return None
    return texts, links


class _Crawl(gdb.MICommand):
    """``-tracelab-crawl {"roots", "skip", "max_nodes", "low_guard"}``: struct closure.

    Breadth-first from ``roots`` (``[address, type name]``), following only pointer
    members whose target is a struct or union. An address in ``skip`` (released memory)
    or below ``low_guard`` is never read; each address is read once; at most
    ``max_nodes`` blocks are read (``truncated`` says more were queued).

    The reply is compact: ``layouts`` maps each type read to its member names, and each
    block is ``[address, type, texts]`` with one text per name, exactly as a
    whole-struct print shows the member, or ``null`` texts when the type is unknown or
    the memory cannot be read (which does not stop the others).
    """

    def __init__(self) -> None:
        super().__init__("-tracelab-crawl")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        args = _arguments(arguments)
        roots = _roots_arg(args)
        skip = frozenset(_int_arg_list(args, "skip"))
        max_nodes = _int_arg(args, "max_nodes")
        low_guard = _int_arg(args, "low_guard")
        inferior = gdb.selected_inferior()
        queue: list[tuple[int, str]] = []
        queued: set[int] = set()
        for address, type_name in roots:
            if address not in queued and address not in skip and address >= low_guard:
                queued.add(address)
                queue.append((address, type_name))
        blocks: list[list[Any]] = []
        layouts: dict[str, list[str]] = {}
        head = 0
        while head < len(queue) and len(blocks) < max_nodes:
            address, type_name = queue[head]
            head += 1
            layout = _layout(type_name)
            read = None if layout is None else _read_texts(inferior, address, layout)
            if layout is None or read is None:
                blocks.append([address, type_name, None])
                continue
            texts, links = read
            if type_name not in layouts:
                layouts[type_name] = layout.names
            blocks.append([address, type_name, texts])
            for target, target_type in links:
                if target >= low_guard and target not in skip and target not in queued:
                    queued.add(target)
                    queue.append((target, target_type))
        return _reply({"layouts": layouts, "blocks": blocks, "truncated": head < len(queue)})


# ----------------------------------------------------------------- journal spill
_SPILL_HOOK = "__tracelab_journal_spill"
_HEAD = struct.Struct("=8sIIQQ")
"""magic, version, record_size, capacity, reserved: the header's leading words."""
_RESERVED_AT = 24
_LOST_AT = 32
_LAPS_AT = 52
_WORD32 = struct.Struct("=I")
_WORD64 = struct.Struct("=Q")


class _Journal:
    """Full laps of the allocator journal, held in GDB until the backend fetches them.

    The layout comes from the backend (``-tracelab-journal-arm``): this file never parses
    records, it only checks that a lap is complete (every commit word set) before it
    copies the records out and clears them. Past ``max_records`` held (spilled, not yet
    fetched), it stops spilling for good and sets the overflow bit instead, so the
    journal fills up and is reported lost: a lap is never overwritten unread.
    """

    def __init__(self, args: dict[str, Any]) -> None:
        magic = base64.b64decode(_str_arg(args, "magic"))
        if len(magic) != 8:
            raise gdb.GdbError("argument 'magic' must be 8 bytes")
        self.magic = magic
        self.version = _int_arg(args, "version")
        self.header_size = _int_arg(args, "header_size")
        self.record_size = _int_arg(args, "record_size")
        self.capacity = _int_arg(args, "capacity")
        self.max_records = _int_arg(args, "max_records")
        self.overflow_bit = _int_arg(args, "overflow_bit")
        if self.record_size % 4 or self.record_size == 0 or self.header_size < _LAPS_AT + 4:
            raise gdb.GdbError("unsupported journal layout")
        self.laps: list[bytes] = []
        self.first = 0
        """Lap index of ``laps[0]``: earlier laps were fetched and dropped."""
        self.count = 0
        self.held = 0
        """Records spilled and not fetched yet: bounded by ``max_records``."""
        self.capped = False
        self.address: int | None = None
        self.error: str | None = None

    def spill(self, address: int) -> None:
        if self.error is not None or self.capped:
            return
        if self.address is None:
            self.address = address
        elif address != self.address:
            self.error = f"journal spill hook called with another header ({address:#x})"
            return
        inferior = gdb.selected_inferior()
        magic, version, record_size, capacity, reserved = _HEAD.unpack(
            bytes(inferior.read_memory(address, _HEAD.size))
        )
        if (magic, version, record_size, capacity) != (
            self.magic,
            self.version,
            self.record_size,
            self.capacity,
        ):
            self.error = "journal header changed under the debugger"
            return
        count = min(reserved, capacity)
        if count == 0:
            return
        base = address + self.header_size
        last = base + (count - 1) * self.record_size
        (commit,) = _WORD32.unpack(bytes(inferior.read_memory(last, 4)))
        if commit != count:
            return  # the newest record is still being written: the next append calls again
        records = bytes(inferior.read_memory(base, count * self.record_size))
        commits = memoryview(records).cast("I")[:: self.record_size // 4]
        if commits.tolist() != list(range(1, count + 1)):
            return  # a thread holds a reserved record: the next append calls again
        if self.held + count > self.max_records:
            (lost,) = _WORD32.unpack(bytes(inferior.read_memory(address + _LOST_AT, 4)))
            inferior.write_memory(address + _LOST_AT, _WORD32.pack(lost | self.overflow_bit))
            self.capped = True
            return
        self.laps.append(records)
        self.held += count
        self.count += 1
        inferior.write_memory(base, bytes(len(records)))
        inferior.write_memory(address + _RESERVED_AT, _WORD64.pack(0))
        inferior.write_memory(address + _LAPS_AT, _WORD32.pack(self.count))

    def fetch(self, from_lap: int, max_laps: int) -> dict[str, Any]:
        """Laps ``from_lap`` on (at most ``max_laps``), handed out once: the laps returned
        and every lap before them are dropped, so only unfetched laps count against
        ``max_records``. A lost reply breaks the MI channel and ends the session, so no
        lap is ever asked for twice."""
        if from_lap < self.first or from_lap > self.count:
            raise gdb.GdbError(f"lap {from_lap} is not held (laps {self.first}..{self.count})")
        upto = from_lap - self.first + max(0, max_laps)
        chunk = self.laps[from_lap - self.first : upto]
        reply = {
            "laps": self.count,
            "records": [base64.b64encode(lap).decode("ascii") for lap in chunk],
            "capped": self.capped,
            "error": self.error,
        }
        self.held -= sum(len(lap) for lap in self.laps[:upto]) // self.record_size
        del self.laps[:upto]
        self.first = from_lap + len(chunk)
        return reply


class _SpillBreakpoint(gdb.Breakpoint):
    """Internal breakpoint on the shim's spill hook; it never stops the program."""

    def __init__(self, journal: _Journal) -> None:
        super().__init__(_SPILL_HOOK, internal=True)
        self.silent = True
        self.journal = journal

    def stop(self) -> bool:
        try:
            self.journal.spill(int(gdb.newest_frame().read_var("hdr")))
        except Exception as exc:  # reported to the backend, never lost
            # An exception escaping stop() would halt the program; the backend reads
            # this error with the next spill fetch and marks the journal corrupt.
            self.journal.error = f"journal spill failed: {exc}"
        return False


_JOURNAL: list[_Journal] = []
"""The armed journal (at most one per session)."""


class _JournalArm(gdb.MICommand):
    """``-tracelab-journal-arm {layout}``: spill full journal laps from now on.

    Replies ``{"armed": false}`` when the binary has no spill hook (not instrumented).
    """

    def __init__(self) -> None:
        super().__init__("-tracelab-journal-arm")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        journal = _Journal(_arguments(arguments))
        if _JOURNAL:
            raise gdb.GdbError("the journal is already armed")
        if gdb.lookup_global_symbol(_SPILL_HOOK) is None:
            return _reply({"armed": False})
        _SpillBreakpoint(journal)
        _JOURNAL.append(journal)
        return _reply({"armed": True})


class _JournalSpill(gdb.MICommand):
    """``-tracelab-journal-spill {"from_lap", "max_laps"}``: spilled laps, base64."""

    def __init__(self) -> None:
        super().__init__("-tracelab-journal-spill")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        args = _arguments(arguments)
        if not _JOURNAL:
            raise gdb.GdbError("the journal is not armed")
        return _reply(_JOURNAL[0].fetch(_int_arg(args, "from_lap"), _int_arg(args, "max_laps")))


_Hello()
_Frames()
_Symbols()
_Crawl()
_JournalArm()
_JournalSpill()
