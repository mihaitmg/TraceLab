"""Syntactic memory accesses of one C source line.

Every pointer dereference on a line is recorded with the expression it
dereferences (its *base*), whether it reads or writes memory, and which plain
local receives the value of a read::

    int stale = gone->id;     member read through ``gone`` into ``stale``
    *slot = v;                deref write through ``slot``
    total += scores[k];       subscript read of ``scores`` at ``k`` into ``total``
    a[i][j] = 0;              subscript read ``a[i]`` (a row), subscript write ``a[i][j]``

Accesses come from C syntax alone: no variable, field or type name is special.
``sizeof`` operands are never evaluated and ``&p->f`` / ``&a[i]`` only compute an
address, so neither counts as an access. Shapes the analysis cannot follow (casts
of expressions, calls returning pointers) are skipped rather than guessed.

The line is also scanned for plain variables it assigns (a later write clears a
tainted value) and for heap allocations whose byte size can be captured before
the allocation runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal, cast

from tracelab.analysis.c_lexicon import C_SYNTAX_KEYWORDS, IDENT, is_side_effect_free
from tracelab.analysis.declarations import parse_declaration, split_c_declarators
from tracelab.analysis.pointer_usage import is_unary_star

AccessKind = Literal["member", "deref", "subscript"]
AccessMode = Literal["read", "write"]
StepOp = Literal["->", ".", "[]"]
AllocKind = Literal["malloc", "calloc", "realloc"]

_IDENT_RE = re.compile(IDENT)
_PLAIN_IDENT_RE = re.compile(rf"^{IDENT}$")
_SIZEOF_RE = re.compile(r"\bsizeof\b")
_UNARY_OPERAND_RE = re.compile(rf"[\s*&]*{IDENT}(?:\s*(?:->|\.)\s*{IDENT}|\s*\[[^\[\]]*\])*")
_CONTROL_HEAD_RE = re.compile(r"\b(if|while|for|switch)\s*\(")
_LEADING_KEYWORD_RE = re.compile(
    r"^(?:else\b|do\b|return\b|goto\s+\w+|case\b[^:]*:|default\s*:)\s*"
)
_ALLOCATION_RE = re.compile(
    rf"(?<![\w.>])({IDENT}(?:\s*(?:->|\.)\s*{IDENT}|\s*\[[^\[\]]*\])*)\s*=(?!=)\s*"
    rf"(?:\([^()]*\)\s*)?\b(malloc|calloc|realloc)\s*\("
)
_TRAILING_DIMS_RE = re.compile(r"(\s*\[[^\]]*\])+$")
_LAST_IDENT_RE = re.compile(rf"({IDENT})\s*$")
_NON_ROOT_WORDS = C_SYNTAX_KEYWORDS | {"return", "case", "goto", "default", "else", "do"}
_COMPOUND_PREFIXES = frozenset("+-*/%&|^")


@dataclass(frozen=True, slots=True)
class PathStep:
    op: StepOp
    arg: str
    """Field name (``->`` / ``.``) or subscript expression (``[]``)."""


@dataclass(frozen=True, slots=True)
class MemoryAccess:
    expression: str
    """The access as written: ``gone->id``, ``*p``, ``a[i][j]``."""
    base: str
    """The pointer or array expression dereferenced or indexed."""
    root: str
    """The variable the access path starts from."""
    path: tuple[PathStep, ...]
    """Steps from :attr:`root` to :attr:`base`."""
    kind: AccessKind
    mode: AccessMode
    index: str | None = None
    """Subscript expression (``subscript`` accesses)."""
    target: str | None = None
    """Plain local receiving the value of a read."""
    guards: tuple[str, ...] = ()
    """Bases of the dereferences the evaluation of :attr:`base` itself performs."""


@dataclass(frozen=True, slots=True)
class Allocation:
    lvalue: str
    """Where the allocator result is stored: ``buf``, ``g->adj``."""
    size_expr: str
    """Byte count requested, as a C expression (``n * sizeof(int)``); empty for a
    ``realloc`` whose size cannot be evaluated without side effects."""
    kind: AllocKind
    source: str | None = None
    """``realloc``'s first argument when it is side-effect-free (``None``: not capturable)."""


@dataclass(frozen=True, slots=True)
class LineEffects:
    accesses: tuple[MemoryAccess, ...] = ()
    assigned: frozenset[str] = frozenset()
    """Plain variables the line writes (assignment, declaration, ``++``, ``&x`` argument)."""
    allocations: tuple[Allocation, ...] = ()


@dataclass(slots=True)
class _Chain:
    root: str
    steps: list[PathStep]
    star: bool
    address_of: bool
    mutated: bool


@dataclass(slots=True)
class _Collector:
    accesses: list[MemoryAccess] = field(default_factory=list)
    assigned: set[str] = field(default_factory=set)

    def add(self, access: MemoryAccess) -> None:
        if access not in self.accesses:
            self.accesses.append(access)


# --------------------------------------------------------------------- public
@lru_cache(maxsize=4096)
def analyze_line(line: str) -> LineEffects:
    """Accesses, assigned plain variables and allocations of one cleaned source line."""
    if not line.strip():
        return LineEffects()
    out = _Collector()
    for stmt, may_declare in _statements(strip_sizeof(line)):
        _statement(stmt, out, may_declare=may_declare)
    return LineEffects(
        accesses=tuple(out.accesses),
        assigned=frozenset(out.assigned),
        allocations=find_allocations(line),
    )


def find_allocations(line: str) -> tuple[Allocation, ...]:
    """``lvalue = (T *) malloc / calloc / realloc (...)`` with a side-effect-free size."""
    found: list[Allocation] = []
    for match in _ALLOCATION_RE.finditer(line):
        open_idx = match.end() - 1
        close = _matching(line, open_idx)
        args = split_c_declarators(line[open_idx + 1 : close])
        func = cast(AllocKind, match.group(2))
        source: str | None = None
        if func == "malloc" and len(args) == 1:
            size = args[0]
        elif func == "calloc" and len(args) == 2:
            size = f"({args[0]}) * ({args[1]})"
        elif func == "realloc" and len(args) == 2:
            size = args[1]
            if is_side_effect_free(_SIZEOF_RE.sub(" ", args[0])):
                source = args[0].strip()
        else:
            continue
        if not is_side_effect_free(_SIZEOF_RE.sub(" ", size)):
            if func != "realloc":
                continue
            size = ""  # the block still moves: the caller must not keep the old size
        lvalue = re.sub(r"\s+", "", match.group(1))
        found.append(Allocation(lvalue, size.strip(), func, source))
    return tuple(found)


def strip_sizeof(text: str) -> str:
    """Replace every ``sizeof`` operand with ``0``: it is never evaluated."""
    if "sizeof" not in text:
        return text
    parts: list[str] = []
    pos = 0
    while (match := _SIZEOF_RE.search(text, pos)) is not None:
        parts.append(text[pos : match.start()])
        end = _skip_ws(text, match.end())
        if end < len(text) and text[end] == "(":
            end = _matching(text, end) + 1
        else:
            operand = _UNARY_OPERAND_RE.match(text, end)
            end = operand.end() if operand else end
        parts.append(" 0 ")
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


# --------------------------------------------------------------------- statements
def _statements(line: str) -> list[tuple[str, bool]]:
    """Split on top-level ``;`` and braces; control headers become their own statements.

    The flag tells whether a declaration may stand there: never in a control header, but
    for the first clause of a ``for``.
    """
    text = line.replace("{", ";").replace("}", ";")
    pieces: list[tuple[str, bool]] = []
    depth = 0
    start = idx = 0
    while idx < len(text):
        head = _CONTROL_HEAD_RE.match(text, idx) if depth == 0 else None
        if head is not None and (idx == 0 or not (text[idx - 1].isalnum() or text[idx - 1] == "_")):
            pieces.append((text[start:idx], True))
            open_idx = head.end() - 1
            close = _matching(text, open_idx)
            header = text[open_idx + 1 : close]
            if head.group(1) == "for":
                clauses = _split_top_level(header, ";")
                pieces.extend((clause, k == 0) for k, clause in enumerate(clauses))
            else:
                pieces.append((header, False))
            idx = start = close + 1
            continue
        ch = text[idx]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            pieces.append((text[start:idx], True))
            start = idx + 1
        idx += 1
    pieces.append((text[start:], True))
    return [(p.strip(), declares) for p, declares in pieces if p.strip()]


def _statement(stmt: str, out: _Collector, *, may_declare: bool = True) -> None:
    """``n * p[i];`` reads as a declaration of ``p`` only where one ``may_declare``."""
    text = stmt.strip()
    while (lead := _LEADING_KEYWORD_RE.match(text)) is not None and lead.end() > 0:
        if text.startswith(("return", "else", "do")):
            may_declare = False
        text = text[lead.end() :].strip()
    if not text:
        return
    if may_declare and parse_declaration(text):
        for item in split_c_declarators(text):
            eq = _assignment_at(item)
            if eq is None:
                continue
            lhs = _TRAILING_DIMS_RE.sub("", item[: eq[0]]).strip()
            name = _LAST_IDENT_RE.search(lhs)
            if name is None:
                continue
            out.assigned.add(name.group(1))
            _expression(item[eq[1] :], out, target=name.group(1))
        return

    eq = _assignment_at(text)
    if eq is None:
        _expression(text, out, target=None)
        return
    lhs, rhs = text[: eq[0]].strip(), text[eq[1] :]
    target: str | None = None
    if _PLAIN_IDENT_RE.match(lhs) and lhs not in _NON_ROOT_WORDS:
        target = lhs
        out.assigned.add(lhs)
    else:
        _expression(lhs, out, target=None, write_outer=True)
    if _assignment_at(rhs) is not None:
        _statement(rhs, out, may_declare=False)  # chained ``a = b = c``
    _expression(rhs, out, target=target)


def _assignment_at(text: str) -> tuple[int, int] | None:
    """``(lhs end, rhs start)`` of the first top-level (compound) assignment, if any."""
    depth = 0
    idx = 0
    while idx < len(text):
        ch = text[idx]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "=" and depth == 0:
            nxt = text[idx + 1] if idx + 1 < len(text) else ""
            prev = text[idx - 1] if idx else ""
            if nxt == "=":
                idx += 2
                continue
            if prev in "=!":
                idx += 1
                continue
            if prev in "<>":
                # ``<<=`` / ``>>=`` assign; ``<=`` / ``>=`` compare.
                if idx >= 2 and text[idx - 2] == prev:
                    return idx - 2, idx + 1
                idx += 1
                continue
            if prev in _COMPOUND_PREFIXES:
                return idx - 1, idx + 1
            return idx, idx + 1
        idx += 1
    return None


# --------------------------------------------------------------------- expressions
def _expression(
    expr: str, out: _Collector, *, target: str | None, write_outer: bool = False
) -> None:
    chains, indices = _chains(expr)
    for pos, chain in enumerate(chains):
        is_lvalue = write_outer and pos == len(chains) - 1
        accesses = _chain_accesses(chain)
        if not chain.steps and not chain.star and (chain.mutated or chain.address_of):
            out.assigned.add(chain.root)
        for k, access in enumerate(accesses):
            outer = k == len(accesses) - 1
            writes = outer and (is_lvalue or chain.mutated)
            out.add(
                MemoryAccess(
                    expression=access.expression,
                    base=access.base,
                    root=access.root,
                    path=access.path,
                    kind=access.kind,
                    mode="write" if writes else "read",
                    index=access.index,
                    target=None if writes or write_outer else target,
                    guards=access.guards,
                )
            )
    for index in indices:
        _expression(index, out, target=None)


def _chain_accesses(chain: _Chain) -> list[MemoryAccess]:
    """Every dereference along ``root(->f | .f | [i])* `` plus a leading ``*``."""
    accesses: list[MemoryAccess] = []
    prefix = chain.root
    path: list[PathStep] = []
    guards: list[str] = []

    def add(expression: str, kind: AccessKind, index: str | None = None) -> None:
        accesses.append(
            MemoryAccess(
                expression=expression,
                base=prefix,
                root=chain.root,
                path=tuple(path),
                kind=kind,
                mode="read",
                index=index,
                guards=tuple(guards),
            )
        )
        guards.append(prefix)

    for step in chain.steps:
        if step.op == "->":
            add(f"{prefix}->{step.arg}", "member")
            prefix = f"{prefix}->{step.arg}"
        elif step.op == ".":
            prefix = f"{prefix}.{step.arg}"
        else:
            add(f"{prefix}[{step.arg}]", "subscript", step.arg)
            prefix = f"{prefix}[{step.arg}]"
        path.append(step)
    if chain.star:
        add(f"*{prefix}", "deref")
    if chain.address_of and accesses:
        accesses.pop()  # ``&p->f`` / ``&a[i]``: an address, not a load
    return accesses


def _chains(expr: str) -> tuple[list[_Chain], list[str]]:
    """Postfix access chains of ``expr`` and the subscript expressions inside them."""
    chains: list[_Chain] = []
    indices: list[str] = []
    n = len(expr)
    idx = 0
    while idx < n:
        ch = expr[idx]
        if ch.isdigit():
            while idx < n and (expr[idx].isalnum() or expr[idx] in "._"):
                idx += 1
            continue
        if not (ch.isalpha() or ch == "_"):
            idx += 1
            continue
        ident = _IDENT_RE.match(expr, idx)
        if ident is None:  # unreachable: ``ch`` starts an identifier
            idx += 1
            continue
        end = ident.end()
        root = ident.group(0)
        after = _skip_ws(expr, end)
        before = expr[:idx].rstrip()
        if (
            root in _NON_ROOT_WORDS
            or (after < n and expr[after] == "(")
            or before.endswith(("->", "."))
        ):
            idx = end
            continue
        steps: list[PathStep] = []
        pos = end
        while True:
            k = _skip_ws(expr, pos)
            arrow = expr.startswith("->", k)
            if arrow or (k < n and expr[k] == "." and not expr[k + 1 : k + 2].isdigit()):
                width = 2 if arrow else 1
                member = _IDENT_RE.match(expr, _skip_ws(expr, k + width))
                if member is None:
                    break
                steps.append(PathStep("->" if width == 2 else ".", member.group(0)))
                pos = member.end()
            elif k < n and expr[k] == "[":
                close = _matching(expr, k)
                index = expr[k + 1 : close].strip()
                steps.append(PathStep("[]", index))
                indices.append(index)
                pos = close + 1
            else:
                break
        tail = expr[pos:].lstrip()
        # ``is_unary_star`` only inspects the text before the operator, so it also tells
        # a unary ``&`` from a binary one.
        unary = is_unary_star(before, len(before) - 1) if before else False
        star = unary and before.endswith("*") and not before.endswith("**")
        address_of = unary and before.endswith("&") and not before.endswith("&&")
        mutated = before.endswith(("++", "--")) or tail.startswith(("++", "--"))
        chains.append(_Chain(root, steps, star, address_of, mutated))
        idx = pos
    return chains, indices


# --------------------------------------------------------------------- helpers
def _skip_ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def _matching(text: str, open_idx: int) -> int:
    """Index of the bracket closing ``text[open_idx]`` (or the last index when unbalanced)."""
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return idx
    return len(text) - 1


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:idx])
            start = idx + 1
    parts.append(text[start:])
    return parts
