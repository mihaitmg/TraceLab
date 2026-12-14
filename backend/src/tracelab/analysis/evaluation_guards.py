"""What has to hold for a piece of a source line to run.

A stop proves that its line starts to run, not that all of it does: ``i < 4 && a[i]``,
``p ? p->v : 0`` and ``if (p) p->v = 1;`` reach their access only if a guard lets them.
:func:`guarded_pieces` splits a line into expressions and tells which branch of which
control statement each one sits in; :func:`conditions_before` adds the short circuits and
ternaries in front of one position of an expression. Nothing is evaluated here:
:func:`is_checkable` tells which conditions a debugger may be asked about.

A statement the line continues (``before``) is read too, but for a control header closed
on an earlier line: stopping on the body is the proof that it let the body run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Literal

from tracelab.analysis.c_lexicon import IDENT, STDLIB_FUNCTIONS, is_side_effect_free
from tracelab.analysis.pointer_usage import is_unary_star

_SIZEOF_RE = re.compile(r"\bsizeof\b")
_UNARY_OPERAND_RE = re.compile(rf"[\s*&]*{IDENT}(?:\s*(?:->|\.)\s*{IDENT}|\s*\[[^\[\]]*\])*")
_CONTROL_HEAD_RE = re.compile(r"\b(if|while|for|switch)\s*\(")
_ELSE_RE = re.compile(r"\belse\b")
_DO_RE = re.compile(r"\bdo\b")
_LABEL_RE = re.compile(r"\b(?:case\b[^:;{}]*|default\s*):")
_JUMP_RE = re.compile(r"\b(?:return|break|continue|goto)\b")
_CALL_RE = re.compile(rf"\b({IDENT})\s*\(|[)\]]\s*\(")
_RETURNS = (STDLIB_FUNCTIONS - {"exit", "abort", "assert", "__assert_fail"}) | {
    *("if", "for", "while", "switch", "sizeof", "else"),
}
"""Names before a parenthesis after which the program always goes on."""
_LEADING_WORD_RE = re.compile(r"^\s*(?:return|case)\b")
_COMPOUND_PREFIXES = frozenset("+-*/%&|^")


@dataclass(frozen=True, slots=True)
class Condition:
    text: str
    """A C expression (``""``: unknown, so never proven)."""
    holds: bool
    """Whether it has to be true or false."""


UNPROVEN = Condition("", holds=True)
"""Nothing on the line tells whether what depends on it runs."""


LoopClause = Literal["test", "step"]
"""A clause of a ``for`` header. The test runs after the start or the step, so it reads what
they assigned; the step runs after the body only, never when the loop is entered."""


@dataclass(frozen=True, slots=True)
class Piece:
    """One expression or declaration of a line."""

    text: str
    may_declare: bool = True
    """A declaration may stand here: not in a control header, but for a ``for``'s start."""
    conditions: tuple[Condition, ...] = ()
    lead: str = ""
    """The part of the same expression written on earlier lines."""
    clause: LoopClause | None = None


def _may_leave(branch: str) -> bool:
    """A branch that may skip what follows it: a jump, or a call that may never return."""
    return _JUMP_RE.search(branch) is not None or any(
        call.group(1) not in _RETURNS for call in _CALL_RE.finditer(branch)
    )


def is_checkable(condition: Condition, assigned: frozenset[str]) -> bool:
    """The condition can be evaluated before the line runs and means the same on it: no
    side effect, no memory read through a pointer, no name the line assigns."""
    text = strip_sizeof(condition.text)
    if not text.strip() or not is_side_effect_free(text) or "->" in text or "[" in text:
        return False
    if any(char == "*" and is_unary_star(text, i) for i, char in enumerate(text)):
        return False
    return not assigned.intersection(re.findall(IDENT, text))


# --------------------------------------------------------------------- short circuits
@dataclass(slots=True)
class _Level:
    """Conditions of one bracket level, up to the position reached."""

    start: int
    """Where the operands of the next ``||`` or ``?`` start."""
    factor: int
    """Where the operands of the next ``&&`` start."""
    branches: list[Condition] = field(default_factory=list)
    """Enclosing ternaries; ``holds`` is false in the part after ``:``."""
    alternative: Condition | None = None
    factors: Condition | None = None

    def restart(self, at: int) -> None:
        self.start = self.factor = at
        self.alternative = self.factors = None

    def conditions(self) -> list[Condition]:
        return [*self.branches, *(c for c in (self.alternative, self.factors) if c is not None)]


def conditions_before(expr: str, end: int) -> tuple[Condition, ...]:
    """What the operators of ``expr`` ask for before they evaluate the operand at ``end``."""
    levels = [_Level(0, 0)]

    def operand(start: int, stop: int) -> str:
        return _one_line(_LEADING_WORD_RE.sub("", expr[start:stop]))

    idx = 0
    while idx < end:
        level = levels[-1]
        char, pair = expr[idx], expr[idx : idx + 2]
        width = 1
        if char in "([{":
            levels.append(_Level(idx + 1, idx + 1))
        elif char in ")]}":
            if len(levels) > 1:
                levels.pop()
        elif pair == "&&":
            width = 2
            level.factors = Condition(operand(level.factor, idx), holds=True)
        elif pair == "||":
            width = 2
            level.alternative = Condition(operand(level.start, idx), holds=False)
            level.factors = None
            level.factor = idx + 2
        elif char == "?":
            level.branches.append(Condition(operand(level.start, idx), holds=True))
            level.restart(idx + 1)
        elif char == ":":
            while level.branches and not level.branches[-1].holds:
                level.branches.pop()
            if level.branches:
                level.branches[-1] = replace(level.branches[-1], holds=False)
            level.restart(idx + 1)
        elif char in ",;":
            while level.branches and not level.branches[-1].holds:
                level.branches.pop()
            level.restart(idx + 1)
        elif char == "=" and (assignment := assignment_operator(expr, idx)) is not None:
            level.restart(assignment[1])
        elif pair in ("==", "!=", "<=", ">="):
            width = 2
        idx += width
    return tuple(condition for level in levels for condition in level.conditions())


# --------------------------------------------------------------------- statements
def guarded_pieces(line: str, before: str = "") -> tuple[Piece, ...]:
    """The expressions and declarations of ``line`` in order, with what they depend on;
    ``before`` is the part of its statement written on earlier lines."""
    text = f"{before}\n{line}" if before else line
    return _Scanner(text, len(text) - len(line)).scan()


class _Scanner:
    """Reads the statements of a line as far as their branches go: a fragment of a bigger
    statement is fine, anything it cannot place is :data:`UNPROVEN`."""

    def __init__(self, text: str, cut: int) -> None:
        self.text = text
        self.cut = cut
        """Where the line itself starts."""
        self.pos = 0
        self.pieces: list[Piece] = []
        self.started = False
        """Something of the line already runs before the position reached."""
        self.skipped = False
        """What follows may have been left out by a jump."""

    def scan(self) -> tuple[Piece, ...]:
        while self._more():
            if self.text[self.pos] == "}":  # closes a block opened on an earlier line
                self.pos += 1
                self.skipped |= self.started
            else:
                self._statement(())
        return tuple(self.pieces)

    def read_statement(self) -> None:
        self._statement(())

    def _more(self) -> bool:
        """Skip to the next statement; ``False`` at the end."""
        while self.pos < len(self.text) and (
            self.text[self.pos].isspace() or self.text[self.pos] == ";"
        ):
            self.pos += 1
        return self.pos < len(self.text)

    def _emit(
        self,
        start: int,
        end: int,
        conditions: tuple[Condition, ...],
        *,
        may_declare: bool = True,
        clause: LoopClause | None = None,
    ) -> None:
        lead = self.text[start : self.cut].strip()
        piece = self.text[max(start, self.cut) : end].strip()
        if not piece:
            return
        if self.skipped and UNPROVEN not in conditions:
            conditions = (*conditions, UNPROVEN)
        self.pieces.append(Piece(piece, may_declare, conditions, lead, clause))
        self.started = True

    def _statement(self, conditions: tuple[Condition, ...]) -> None:
        """Read one statement, its branches and nested blocks included."""
        if not self._more() or self.text[self.pos] == "}":
            return
        if self.text[self.pos] == "{":
            self._block(conditions)
        elif (head := _CONTROL_HEAD_RE.match(self.text, self.pos)) is not None:
            self._control(head, conditions)
        elif (orphan := _ELSE_RE.match(self.text, self.pos)) is not None:
            # Its ``if`` is on an earlier line: alone on the line, the stop proves it runs.
            self.pos = orphan.end()
            self.skipped |= self.started
            self._statement(conditions)
        elif (loop := _DO_RE.match(self.text, self.pos)) is not None:
            self.pos = loop.end()
            self._statement(conditions)
            if self._more() and (tail := _CONTROL_HEAD_RE.match(self.text, self.pos)) is not None:
                self._header(tail, conditions)
        elif (label := _LABEL_RE.match(self.text, self.pos)) is not None:
            self.skipped |= self.started  # another case may have run instead
            self.pos = label.end()
            self._statement(conditions)
        else:
            self._simple(conditions)

    def _block(self, conditions: tuple[Condition, ...]) -> None:
        self.pos += 1
        while self._more():
            if self.text[self.pos] == "}":
                self.pos += 1
                return
            self._statement(conditions)

    def _simple(self, conditions: tuple[Condition, ...]) -> None:
        """An expression or declaration, up to its ``;`` (or the brackets it ends at)."""
        start = first = self.pos
        depth = 0
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char in "([":
                depth += 1
            elif char in ")]":
                if depth == 0:  # closes a header opened out of reach: a body follows
                    self._emit(start, self.pos, conditions)
                    self.pos += 1
                    self.skipped = True
                    return
                depth -= 1
            elif depth == 0 and char in ";}":
                break
            elif depth == 0 and char == "{":  # an initializer, or the body of a definition
                self._emit(start, self.pos, conditions)
                self._block(conditions)
                start = self.pos
                continue
            elif (
                depth == 0
                and self.pos > first
                and _CONTROL_HEAD_RE.match(self.text, self.pos) is not None
            ):
                break
            self.pos += 1
        self._emit(start, self.pos, conditions)
        if not conditions and _JUMP_RE.match(self.text, first) is not None:
            self.skipped = True

    def _header(self, head: re.Match[str], conditions: tuple[Condition, ...]) -> str:
        """Emit the clauses of a control header; the text its body depends on."""
        opened = head.end() - 1
        close = matching(self.text, opened)
        closed = self.text[close] == ")" and close > opened
        end = close if closed else len(self.text)
        self.pos = end + 1
        if head.group(1) != "for":
            self._emit(opened + 1, end, conditions, may_declare=False)
            return _one_line(self.text[opened + 1 : end])
        clauses = split_top_level(self.text[opened + 1 : end], ";")
        start = opened + 1
        kinds: tuple[LoopClause | None, ...] = (None, "test", "step")
        for clause, kind in zip(clauses, kinds, strict=False):
            self._emit(
                start, start + len(clause), conditions, may_declare=kind is None, clause=kind
            )
            start += len(clause) + 1
        return _one_line(clauses[1]) if len(clauses) > 1 else ""

    def _control(self, head: re.Match[str], conditions: tuple[Condition, ...]) -> None:
        keyword = head.group(1)
        condition = self._header(head, conditions)
        body_at, first_piece = self.pos, len(self.pieces)
        proven = self.pos <= self.cut  # closed before the line: the stop is in the body
        if keyword == "switch":
            self._statement((*conditions, UNPROVEN))
            return
        if keyword == "for" and not condition:
            self._statement(conditions)
            return
        guard = Condition(condition, holds=True)
        self._statement((*conditions, guard))
        branches = False
        if keyword == "if" and self._more():
            other = _ELSE_RE.match(self.text, self.pos)
            if other is not None:
                branches = True
                self.pos = other.end()
                self._statement((*conditions, Condition(condition, holds=False)))
        if proven and not branches:
            depth = len(conditions)
            self.pieces[first_piece:] = [
                replace(p, conditions=p.conditions[:depth] + p.conditions[depth + 1 :])
                for p in self.pieces[first_piece:]
            ]
        if _may_leave(self.text[body_at : self.pos]):
            self.skipped = True


def statement_end(text: str, start: int) -> int:
    """Where the statement at ``start`` ends, its branches and blocks included."""
    scanner = _Scanner(text, 0)
    scanner.pos = start
    scanner.read_statement()
    return scanner.pos


# --------------------------------------------------------------------- text helpers
def _one_line(text: str) -> str:
    return " ".join(text.split())


def strip_sizeof(text: str) -> str:
    """Replace every ``sizeof`` operand with ``0``: it is never evaluated."""
    parts: list[str] = []
    pos = 0
    while (match := _SIZEOF_RE.search(text, pos)) is not None:
        parts += (text[pos : match.start()], " 0 ")
        pos = sizeof_end(text, match.end())
    parts.append(text[pos:])
    return "".join(parts)


def sizeof_end(text: str, pos: int) -> int:
    """The end of the operand of the ``sizeof`` that ends at ``pos``."""
    start = skip_ws(text, pos)
    if start < len(text) and text[start] == "(":
        return matching(text, start) + 1
    operand = _UNARY_OPERAND_RE.match(text, start)
    return operand.end() if operand else start


def assignment_operator(text: str, idx: int) -> tuple[int, int] | None:
    """``(start, end)`` of the (compound) assignment whose ``=`` is at ``idx``, if it is one."""
    prev = text[idx - 1] if idx else ""
    if text[idx + 1 : idx + 2] == "=" or (prev and prev in "=!"):
        return None
    if prev and prev in "<>":  # ``<<=`` / ``>>=`` assign; ``<=`` / ``>=`` compare
        return (idx - 2, idx + 1) if idx >= 2 and text[idx - 2] == prev else None
    return (idx - 1, idx + 1) if prev in _COMPOUND_PREFIXES else (idx, idx + 1)


def skip_ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def matching(text: str, open_idx: int) -> int:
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


def split_top_level(text: str, sep: str) -> list[str]:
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
