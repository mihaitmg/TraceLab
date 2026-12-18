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
tainted value). An access whose pointer an earlier statement of the same line rebinds
(``p = malloc(n); p->id = 1;``) is marked :attr:`MemoryAccess.rebound`: the value seen
before the line runs is not the one it goes through.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Literal

from tracelab.analysis.c_lexicon import C_SYNTAX_KEYWORDS, IDENT
from tracelab.analysis.declarations import (
    declares_in_parentheses,
    parenthesised_name,
    parse_declaration,
    split_c_declarators,
)
from tracelab.analysis.evaluation_guards import (
    Condition,
    LoopClause,
    assignment_operator,
    conditions_before,
    guarded_pieces,
    matching,
    sizeof_end,
    skip_ws,
)
from tracelab.analysis.pointer_usage import is_unary_star

AccessKind = Literal["member", "deref", "subscript"]
AccessMode = Literal["read", "write"]
StepOp = Literal["->", ".", "[]"]

_IDENT_RE = re.compile(IDENT)
_PLAIN_IDENT_RE = re.compile(rf"^{IDENT}$")
_LEADING_KEYWORD_RE = re.compile(
    r"^(?:else\b|do\b|return\b|goto\s+\w+|case\b[^:]*:|default\s*:)\s*"
)
_TRAILING_DIMS_RE = re.compile(r"(\s*\[[^\]]*\])+$")
_LAST_IDENT_RE = re.compile(rf"({IDENT})\s*$")
_NON_ROOT_WORDS = C_SYNTAX_KEYWORDS | {"return", "case", "goto", "default", "else", "do"}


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
    conditions: tuple[Condition, ...] = ()
    """What has to hold, beyond the line being reached, for the access to run."""
    clause: LoopClause | None = None
    """The clause of a ``for`` header the access sits in, but for its start."""
    rebound: bool = False
    """An earlier statement of the line may assign :attr:`root` or a prefix of
    :attr:`base`: the access goes through a value the stop before the line never saw."""

    def prefixes(self) -> tuple[str, ...]:
        """:attr:`root` and every longer prefix of :attr:`base`, spelled as accesses are."""
        prefix = self.root
        out = [prefix]
        for step in self.path:
            prefix = f"{prefix}[{step.arg}]" if step.op == "[]" else f"{prefix}{step.op}{step.arg}"
            out.append(prefix)
        return tuple(out)


@dataclass(frozen=True, slots=True)
class LineEffects:
    accesses: tuple[MemoryAccess, ...] = ()
    assigned: frozenset[str] = frozenset()
    """Plain variables the line writes (assignment, declaration, ``++``, ``&x`` argument)."""


@dataclass(slots=True)
class _Chain:
    start: int
    root: str
    steps: list[PathStep]
    star: bool
    address_of: bool
    mutated: bool


@dataclass(frozen=True, slots=True)
class _Guards:
    """What an expression depends on, before its own operators are looked at."""

    lead: str = ""
    """The part of the expression written on earlier lines."""
    conditions: tuple[Condition, ...] = ()
    clause: LoopClause | None = None

    def at(self, expr: str, pos: int) -> tuple[Condition, ...]:
        lead = f"{self.lead} " if self.lead else ""
        return (*self.conditions, *conditions_before(lead + expr, len(lead) + pos))


@dataclass(slots=True)
class _Collector:
    accesses: list[MemoryAccess] = field(default_factory=list)
    assigned: set[str] = field(default_factory=set)
    rebinds: frozenset[str] = frozenset()
    """Plain variables and lvalue paths earlier statements of the line write."""
    lvalues: set[str] = field(default_factory=set)
    """Written paths no dereference spells (``s.p = q``, ``s.p++``, ``&q->buf``)."""

    def add(self, access: MemoryAccess) -> None:
        """Keep ``access`` unless the line has it already under no further condition."""
        if access.clause is None and self.rebinds.intersection(access.prefixes()):
            access = replace(access, rebound=True)
        if not any(
            replace(access, conditions=known.conditions) == known
            and set(known.conditions) <= set(access.conditions)
            for known in self.accesses
        ):
            self.accesses.append(access)


# --------------------------------------------------------------------- public
@lru_cache(maxsize=4096)
def analyze_line(line: str, before: str = "") -> LineEffects:
    """Accesses and assigned plain variables of one cleaned source line; ``before`` is the
    part of its statement on earlier lines, which may guard what the line holds."""
    if not line.strip():
        return LineEffects()
    out = _Collector()
    for piece in guarded_pieces(line, before):
        _statement(
            piece.text, out, _Guards(piece.lead, piece.conditions, piece.clause), piece.may_declare
        )
        _sequence(out, _Guards(clause=piece.clause))
    return LineEffects(
        accesses=tuple(out.accesses),
        assigned=frozenset(out.assigned),
    )


# --------------------------------------------------------------------- statements
def strip_leading_keywords(stmt: str, may_declare: bool) -> tuple[str, bool]:
    """``stmt`` without its ``return`` / ``else`` / ``case x:`` heads, and whether a
    declaration may still follow them."""
    text = stmt.strip()
    while (lead := _LEADING_KEYWORD_RE.match(text)) is not None and lead.end() > 0:
        if text.startswith(("return", "else", "do")):
            may_declare = False
        text = text[lead.end() :].strip()
    return text, may_declare


def _statement(stmt: str, out: _Collector, guards: _Guards, may_declare: bool) -> None:
    """``n * p[i];`` reads as a declaration of ``p`` only where one ``may_declare``."""
    text, may_declare = strip_leading_keywords(stmt, may_declare)
    if not text:
        return
    if may_declare and (parse_declaration(text) or declares_in_parentheses(text)):
        for item in split_c_declarators(text):
            eq = _assignment_at(item)
            if eq is None:
                continue
            name = _declared_name(item[: eq[0]])
            if name is None:
                continue
            out.assigned.add(name)
            _assignment(item[eq[1] :], out, guards, (name,))
            _sequence(out, guards)  # each init-declarator is a full expression
        return
    _assignment(text, out, guards, ())


def _sequence(out: _Collector, guards: _Guards) -> None:
    """A sequence point: what ran so far rebinds the pointers of what follows."""
    if guards.clause is None:  # a ``for`` clause runs in its own order (test, body, step)
        out.rebinds = _written(out)


def _assignment(text: str, out: _Collector, guards: _Guards, targets: tuple[str, ...]) -> None:
    """``text`` read as ``lhs = lhs = … = value``: every ``lhs`` is written, and only the
    value is read, into ``targets`` and every plain ``lhs``. The value of ``*p = 5`` is the
    value stored, so ``a = *p = 5`` never loads ``*p`` back. A comma expression
    (``a = 1, b = c[9]``) is one such assignment per operand, run left to right; only the
    last operand is the value ``targets`` receive."""
    *heads, text = _comma_operands(text)
    for head in heads:
        _assignment(head, out, guards, ())
        _sequence(out, guards)
    value = text
    while (eq := _assignment_at(value)) is not None:
        lhs, value = value[: eq[0]].strip(), value[eq[1] :]
        if _PLAIN_IDENT_RE.match(lhs) and lhs not in _NON_ROOT_WORDS:
            targets = (*targets, lhs)
            out.assigned.add(lhs)
        else:
            _expression(lhs, out, guards, target=None, write_outer=True)
    for start, end in _ternary_middles(value):
        middle = value[start:end]
        if not _assigns(middle):
            continue
        # The middle runs only if the condition before it holds: read it in that light.
        lead = f"{guards.lead} {value[:start]}" if guards.lead else value[:start]
        _assignment(middle, out, _Guards(lead, guards.conditions, guards.clause), targets)
        value = value[:start] + " " * (end - start) + value[end:]
    for target in targets or (None,):
        _expression(value, out, guards, target=target)


def _written(out: _Collector) -> frozenset[str]:
    """What the statements collected so far may assign: plain variables and lvalues."""
    stores = (a.expression for a in out.accesses if a.mode == "write" and a.clause is None)
    return frozenset((*out.assigned, *out.lvalues, *stores))


def _comma_operands(text: str) -> list[str]:
    """``text`` split at its top-level comma operators. A comma inside brackets is an
    argument separator, and one between a ``?`` and its ``:`` belongs to the middle
    operand (``ok ? a = 1, b : 0``), which is read on its own."""
    operands: list[str] = []
    depth = 0
    open_ternaries = 0
    start = 0
    for idx, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif depth:
            continue
        elif ch == "?":
            open_ternaries += 1
        elif ch == ":" and open_ternaries:
            open_ternaries -= 1
        elif ch == "," and not open_ternaries:
            operands.append(text[start:idx])
            start = idx + 1
    operands.append(text[start:])
    return operands


def _declared_name(declarator: str) -> str | None:
    """``a`` of ``int *a[3]``, ``ft`` of ``int (*ft[2])(int)``."""
    open_idx = declarator.find("(")
    if open_idx != -1:
        return parenthesised_name(declarator[open_idx:])
    name = _LAST_IDENT_RE.search(_TRAILING_DIMS_RE.sub("", declarator).strip())
    return name.group(1) if name else None


def _assignment_at(text: str) -> tuple[int, int] | None:
    """``(lhs end, rhs start)`` of the first top-level (compound) assignment, if any.

    An ``=`` between a ``?`` and its ``:`` belongs to the middle operand of a conditional
    (``ok ? x = a[i] : 0``), not to the expression around it."""
    depth = 0
    open_ternaries = 0
    for idx, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif depth:
            continue
        elif ch == "?":
            open_ternaries += 1
        elif ch == ":" and open_ternaries:
            open_ternaries -= 1
        elif ch == "=" and not open_ternaries:
            operator = assignment_operator(text, idx)
            if operator is not None:
                return operator
    return None


def _ternary_middles(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` of the middle operand of every outermost top-level ``?:``."""
    spans: list[tuple[int, int]] = []
    depth = 0
    opened: list[int] = []
    for idx, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif depth:
            continue
        elif ch == "?":
            opened.append(idx + 1)
        elif ch == ":" and opened:
            start = opened.pop()
            if not opened:
                spans.append((start, idx))
    return spans


def _assigns(expr: str) -> bool:
    """``expr`` holds an assignment outside parentheses, nested ternaries included."""
    return _assignment_at(expr) is not None or any(
        _assigns(expr[start:end]) for start, end in _ternary_middles(expr)
    )


# --------------------------------------------------------------------- expressions
def _expression(
    expr: str,
    out: _Collector,
    guards: _Guards,
    *,
    target: str | None,
    write_outer: bool = False,
) -> None:
    chains, indices = _chains(expr)
    for pos, chain in enumerate(chains):
        is_lvalue = write_outer and pos == len(chains) - 1
        accesses = _chain_accesses(chain)
        conditions = guards.at(expr, chain.start)
        if not chain.star and (chain.mutated or chain.address_of or is_lvalue):
            if not chain.steps:
                if chain.mutated or chain.address_of:
                    out.assigned.add(chain.root)
            elif guards.clause is None:
                out.lvalues.add(_spelled(chain))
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
                    conditions=conditions,
                    clause=guards.clause,
                )
            )
    for start, index in indices:
        _expression(index, out, _Guards("", guards.at(expr, start), guards.clause), target=None)


def _spelled(chain: _Chain) -> str:
    """The whole path of ``chain`` without its leading ``*`` / ``&``, as accesses spell it."""
    text = chain.root
    for step in chain.steps:
        text = f"{text}[{step.arg}]" if step.op == "[]" else f"{text}{step.op}{step.arg}"
    return text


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


def _chains(expr: str) -> tuple[list[_Chain], list[tuple[int, str]]]:
    """Postfix access chains of ``expr`` and the subscript expressions inside them, each
    with where its chain starts."""
    chains: list[_Chain] = []
    indices: list[tuple[int, str]] = []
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
        if root == "sizeof":  # its operand is never evaluated
            idx = sizeof_end(expr, end)
            continue
        after = skip_ws(expr, end)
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
            k = skip_ws(expr, pos)
            arrow = expr.startswith("->", k)
            if arrow or (k < n and expr[k] == "." and not expr[k + 1 : k + 2].isdigit()):
                width = 2 if arrow else 1
                member = _IDENT_RE.match(expr, skip_ws(expr, k + width))
                if member is None:
                    break
                steps.append(PathStep("->" if width == 2 else ".", member.group(0)))
                pos = member.end()
            elif k < n and expr[k] == "[":
                close = matching(expr, k)
                index = expr[k + 1 : close].strip()
                steps.append(PathStep("[]", index))
                indices.append((idx, index))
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
        chains.append(_Chain(idx, root, steps, star, address_of, mutated))
        idx = pos
    return chains, indices
