"""A minimal stand-in for GDB's embedded ``gdb`` module, to unit-test the extension.

:func:`make_fake_gdb` builds a fresh module; :func:`load_extension` imports
``tracelab_gdb.py`` with that module as ``gdb`` and returns the registered MI commands.
Values, types and frames are plain Python objects with just the API the extension uses;
reading through an address in ``FakeGdb.unreadable`` raises ``gdb.MemoryError``.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from types import ModuleType
from typing import Any, ClassVar

from tracelab.gdb.ext import EXTENSION_PATH

POINTER_SIZE = 8

# gdb.TYPE_CODE_* values the extension compares against.
TYPE_CODE_PTR = 1
TYPE_CODE_ARRAY = 2
TYPE_CODE_STRUCT = 3
TYPE_CODE_UNION = 4
TYPE_CODE_INT = 8
TYPE_CODE_FLT = 9
TYPE_CODE_VOID = 10
TYPE_CODE_TYPEDEF = 22
TYPE_CODE_BOOL = 20
TYPE_CODE_CHAR = 21
TYPE_CODE_REF = 16

# gdb.SYMBOL_LOC_* values.
SYMBOL_LOC_STATIC = 4
SYMBOL_LOC_REGISTER = 5
SYMBOL_LOC_ARG = 6
SYMBOL_LOC_REF_ARG = 7
SYMBOL_LOC_REGPARM_ADDR = 8
SYMBOL_LOC_LOCAL = 9
SYMBOL_LOC_TYPEDEF = 10
SYMBOL_LOC_BLOCK = 12
SYMBOL_LOC_COMPUTED = 18


class FakeError(RuntimeError):
    pass


class FakeMemoryError(FakeError):
    pass


@dataclass(eq=False)
class FakeField:
    name: str
    type: FakeType
    bitpos: int = 0
    bitsize: int = 0


@dataclass(eq=False)
class FakeType:
    name: str | None
    code: int
    sizeof: int
    tag: str | None = None
    target_type: FakeType | None = None
    fields_list: list[FakeField] = field(default_factory=list)
    length: int = 0
    is_signed: bool = True
    qualified_from: FakeType | None = None
    """Set on a ``const`` type: the unqualified type it qualifies."""

    def strip_typedefs(self) -> FakeType:
        if self.code == TYPE_CODE_TYPEDEF:
            return self.target().strip_typedefs()
        return self

    def unqualified(self) -> FakeType:
        return self.qualified_from or self

    def const(self) -> FakeType:
        return replace(self, qualified_from=self)

    def target(self) -> FakeType:
        if self.target_type is None:
            raise FakeError("type has no target")
        return self.target_type

    def pointer(self) -> FakeType:
        return FakeType(None, TYPE_CODE_PTR, POINTER_SIZE, target_type=self)

    def fields(self) -> list[FakeField]:
        return list(self.fields_list)

    def __str__(self) -> str:
        if self.qualified_from is not None:
            return f"const {self.qualified_from}"
        if self.code == TYPE_CODE_PTR:
            return f"{self.target()} *"
        if self.code == TYPE_CODE_STRUCT and self.name is None:
            return f"struct {self.tag}"
        return self.name or "?"


def int_type(name: str = "int", size: int = 4, *, signed: bool = True) -> FakeType:
    return FakeType(name, TYPE_CODE_INT, size, is_signed=signed)


def typedef(name: str, target: FakeType) -> FakeType:
    return FakeType(name, TYPE_CODE_TYPEDEF, target.sizeof, target_type=target)


def struct_type(tag: str, fields: list[tuple[str, FakeType]] | None = None) -> FakeType:
    t = FakeType(None, TYPE_CODE_STRUCT, 0, tag=tag)
    for name, ftype in fields or []:
        t.fields_list.append(FakeField(name, ftype))
    t.sizeof = POINTER_SIZE * max(1, len(t.fields_list))
    return t


VOID = FakeType("void", TYPE_CODE_VOID, 1)


@dataclass(eq=False)
class FakeValue:
    """A typed value. Pointers carry an int ``address_value``; structs carry fields."""

    type: FakeType
    text: str = ""
    address_value: int = 0
    members: dict[str, FakeValue] = field(default_factory=dict)
    gdb: FakeGdb | None = None

    def format_string(self, **_: Any) -> str:
        return self.text

    def __int__(self) -> int:
        return self.address_value

    def __getitem__(self, name: str) -> FakeValue:
        return self.members[name]

    def dereference(self) -> FakeValue:
        assert self.gdb is not None
        return self.gdb.deref(self)

    def cast(self, new_type: FakeType) -> FakeValue:
        return FakeValue(new_type, self.text, self.address_value, self.members, self.gdb)

    def fetch_lazy(self) -> None:
        """Values are read eagerly: a bad address already raised on ``dereference``."""


@dataclass(eq=False)
class FakeSymbol:
    name: str
    type: FakeType
    line: int
    is_argument: bool = False
    addr_class: int = SYMBOL_LOC_COMPUTED
    print_name: str = ""

    def __post_init__(self) -> None:
        self.print_name = self.print_name or self.name

    @property
    def is_variable(self) -> bool:
        return not self.is_argument and self.addr_class in {
            SYMBOL_LOC_LOCAL,
            SYMBOL_LOC_STATIC,
            SYMBOL_LOC_REGISTER,
            SYMBOL_LOC_COMPUTED,
        }


@dataclass(eq=False)
class FakeBlock:
    symbols: list[FakeSymbol]
    function: FakeSymbol | None = None
    superblock: FakeBlock | None = None
    is_global: bool = False
    is_static: bool = False

    def __iter__(self) -> Iterator[FakeSymbol]:
        return iter(self.symbols)


@dataclass(eq=False)
class FakeSymtab:
    filename: str
    fullname_value: str

    def fullname(self) -> str:
        return self.fullname_value


@dataclass(eq=False)
class FakeSal:
    symtab: FakeSymtab | None
    line: int


@dataclass(eq=False)
class FakeFrame:
    func: str
    file: str
    line: int
    block_value: FakeBlock | None
    values: dict[str, FakeValue] = field(default_factory=dict)
    older_frame: FakeFrame | None = None
    gdb: FakeGdb | None = None

    def older(self) -> FakeFrame | None:
        return self.older_frame

    def name(self) -> str:
        return self.func

    def find_sal(self) -> FakeSal:
        if not self.file:
            return FakeSal(None, 0)
        return FakeSal(FakeSymtab(self.file, f"/work/{self.file}"), self.line)

    def block(self) -> FakeBlock:
        if self.block_value is None:
            raise RuntimeError("Cannot locate block for frame.")  # not gdb.error, as in GDB
        return self.block_value

    def read_var(self, symbol: FakeSymbol | str, block: FakeBlock | None = None) -> FakeValue:
        name = symbol if isinstance(symbol, str) else symbol.name
        if name not in self.values:
            raise FakeError(f"no variable {name}")
        return self.values[name]

    def select(self) -> None:
        raise AssertionError("the extension must never select a frame")

    def is_valid(self) -> bool:
        return True


class FakeMICommand:
    """Registers each instance in its module's ``commands`` by name."""

    registry: ClassVar[dict[str, FakeMICommand]] = {}

    def __init__(self, name: str) -> None:
        self.name = name
        type(self).registry[name] = self


@dataclass
class FakeInferior:
    gdb: FakeGdb
    pid: int = 1234

    def read_memory(self, address: int, length: int) -> memoryview:
        return memoryview(bytes(self.gdb.read(address, length)))

    def write_memory(self, address: int, buffer: bytes, length: int | None = None) -> None:
        data = bytes(buffer)[: length if length is not None else len(buffer)]
        self.gdb.write(address, data)


@dataclass(eq=False)
class FakeGdb:
    """The state behind one fake ``gdb`` module."""

    module: ModuleType
    types: dict[str, FakeType] = field(default_factory=dict)
    newest: FakeFrame | None = None
    heap: dict[int, FakeValue] = field(default_factory=dict)
    """Address -> the struct value stored there."""
    memory: bytearray = field(default_factory=bytearray)
    memory_base: int = 0
    unreadable: set[int] = field(default_factory=set)
    commands: dict[str, Any] = field(default_factory=dict)
    breakpoints: list[Any] = field(default_factory=list)
    symbols_present: set[str] = field(default_factory=set)
    derefs: list[int] = field(default_factory=list)
    reads: list[int] = field(default_factory=list)
    """Addresses passed to ``Inferior.read_memory``."""

    def deref(self, pointer: FakeValue) -> FakeValue:
        address = int(pointer)
        self.derefs.append(address)
        if address in self.unreadable or address not in self.heap:
            raise FakeMemoryError(f"Cannot access memory at address {address:#x}")
        return self.heap[address]

    def pointer(self, target: FakeType, address: int) -> FakeValue:
        return FakeValue(target.pointer(), f"{address:#x}", address, gdb=self)

    def read(self, address: int, length: int) -> bytes:
        if length <= 0:  # what GDB's ``Inferior.read_memory`` raises, before any read
            raise ValueError("Argument 'count' should be greater than zero")
        self.reads.append(address)
        start = address - self.memory_base
        if start < 0 or start + length > len(self.memory) or address in self.unreadable:
            raise FakeMemoryError(f"Cannot access memory at address {address:#x}")
        return bytes(self.memory[start : start + length])

    def write(self, address: int, data: bytes) -> None:
        start = address - self.memory_base
        if start + len(data) > len(self.memory):
            self.memory.extend(bytes(start + len(data) - len(self.memory)))
        self.memory[start : start + len(data)] = data


def make_fake_gdb(version: str = "15.1") -> FakeGdb:
    module = ModuleType("gdb")
    state = FakeGdb(module=module)

    class MICommand(FakeMICommand):
        registry = state.commands

    class Breakpoint:
        def __init__(self, spec: str, *, internal: bool = False, **_: Any) -> None:
            self.location = spec
            self.internal = internal
            self.enabled = True
            self.silent = False
            state.breakpoints.append(self)

        def delete(self) -> None:
            state.breakpoints.remove(self)

    def lookup_type(name: str) -> FakeType:
        if name == "void":
            return VOID
        if name not in state.types:
            raise FakeError(f"No type named {name}.")
        return state.types[name]

    def newest_frame() -> FakeFrame:
        if state.newest is None:
            raise FakeError("No stack.")
        return state.newest

    def lookup_global_symbol(name: str) -> FakeSymbol | None:
        return FakeSymbol(name, VOID, 0) if name in state.symbols_present else None

    inferior = FakeInferior(state)
    long_type = int_type("long", POINTER_SIZE)

    def value(address: int) -> FakeValue:
        return FakeValue(long_type, str(address), address, gdb=state)

    attrs: dict[str, Any] = {
        "VERSION": version,
        "MICommand": MICommand,
        "Breakpoint": Breakpoint,
        "Value": value,
        "BP_BREAKPOINT": 1,
        "error": FakeError,
        "MemoryError": FakeMemoryError,
        "GdbError": FakeError,
        "lookup_type": lookup_type,
        "newest_frame": newest_frame,
        "selected_inferior": lambda: inferior,
        "lookup_global_symbol": lookup_global_symbol,
        "lookup_static_symbol": lookup_global_symbol,
        "TYPE_CODE_PTR": TYPE_CODE_PTR,
        "TYPE_CODE_ARRAY": TYPE_CODE_ARRAY,
        "TYPE_CODE_STRUCT": TYPE_CODE_STRUCT,
        "TYPE_CODE_UNION": TYPE_CODE_UNION,
        "TYPE_CODE_INT": TYPE_CODE_INT,
        "TYPE_CODE_FLT": TYPE_CODE_FLT,
        "TYPE_CODE_VOID": TYPE_CODE_VOID,
        "TYPE_CODE_TYPEDEF": TYPE_CODE_TYPEDEF,
        "TYPE_CODE_BOOL": TYPE_CODE_BOOL,
        "TYPE_CODE_CHAR": TYPE_CODE_CHAR,
        "TYPE_CODE_REF": TYPE_CODE_REF,
        "TYPE_CODE_RVALUE_REF": 17,
        "SYMBOL_LOC_STATIC": SYMBOL_LOC_STATIC,
        "SYMBOL_LOC_REGISTER": SYMBOL_LOC_REGISTER,
        "SYMBOL_LOC_ARG": SYMBOL_LOC_ARG,
        "SYMBOL_LOC_REF_ARG": SYMBOL_LOC_REF_ARG,
        "SYMBOL_LOC_REGPARM_ADDR": SYMBOL_LOC_REGPARM_ADDR,
        "SYMBOL_LOC_LOCAL": SYMBOL_LOC_LOCAL,
        "SYMBOL_LOC_TYPEDEF": SYMBOL_LOC_TYPEDEF,
        "SYMBOL_LOC_BLOCK": SYMBOL_LOC_BLOCK,
        "SYMBOL_LOC_COMPUTED": SYMBOL_LOC_COMPUTED,
    }
    for key, value in attrs.items():
        setattr(module, key, value)
    return state


@dataclass
class LoadedExtension:
    module: ModuleType
    commands: dict[str, Any]
    gdb: FakeGdb

    def call(self, name: str, *argv: str) -> Any:
        import json

        reply = self.commands[name].invoke(list(argv))
        assert isinstance(reply, dict), reply
        return json.loads(reply["json"])


def load_extension(fake: FakeGdb) -> LoadedExtension:
    """Import ``tracelab_gdb.py`` with ``fake`` as its ``gdb`` module."""
    previous = sys.modules.get("gdb")
    sys.modules["gdb"] = fake.module
    try:
        spec = importlib.util.spec_from_file_location("tracelab_gdb_under_test", EXTENSION_PATH)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        if previous is None:
            sys.modules.pop("gdb", None)
        else:
            sys.modules["gdb"] = previous
    return LoadedExtension(module, fake.commands, fake)
