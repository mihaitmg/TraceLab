"""Scope-aware local variable filtering.

GDB's ``-stack-list-variables`` reports every variable of a frame from the
function prologue onwards, including block-scoped variables whose block has not
been entered and declarations whose initializer has not run yet (so they hold
stack garbage). This module decides, purely from the source and from which lines
have executed in the current frame activation, whether a variable is visible.

A variable is hidden when any of these hold:

1. ``current_line < decl_line``;
2. ``current_line`` lies outside the ``{ ... }`` block (or the ``for`` statement)
   that declares it;
3. ``current_line == decl_line`` and the declaration has not executed yet in this
   activation (a ``for`` header counts as executed from its second visit on);
4. it was declared without an initializer and its first assignment has not run.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from tracelab.analysis.c_lexicon import (
    ADDR_OF_RE,
    ASSIGNMENT_RE,
    IDENT,
    MUTATION_RE,
)
from tracelab.analysis.c_source import CSourceIndex, FunctionSpan
from tracelab.analysis.declarations import parse_declaration

DwarfDeclLookup = Callable[[str], Mapping[str, tuple[int, bool]]]
"""``func_name -> {symbol: (decl_line, is_argument)}`` from the DWARF symbol table.

Raises ``LookupError`` when it cannot answer for ``func`` (another frame is selected,
the debugger rejected the query); any other exception is a real failure and propagates.
"""

_FOR_KEYWORD_RE = re.compile(r"\bfor\s*\(")
_LEADING_LABEL_RE = re.compile(rf"^(?:(?:case\b[^:]*|default|{IDENT})\s*:(?!:)\s*|else\b\s*)+")
_AGGREGATE_HEAD_RE = re.compile(r"^(?:typedef\s+)?(?:struct|union|enum)\b[^()=;]*$")
_NESTED_BRACES_RE = re.compile(r"\{[^{}]*\}")
_OPERAND_WORD_RE = re.compile(rf"({IDENT})$")


@dataclass(slots=True)
class VarScope:
    decl_line: int
    has_init: bool
    is_for_header: bool
    block_start_line: int
    block_end_line: int
    first_assign_line: int | None = None
    is_param: bool = False


def _matching_close(text: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return idx
    return len(text) - 1


def _opens_compound_literal(head: str) -> bool:
    """``head`` (the statement text before a ``{``) ends with the ``(type)`` of a compound
    literal: a parenthesised group after an operator or ``return``. After any other word
    it is a control header or a macro (``if (x) {``, ``FOREACH(i) {``) opening a block."""
    if not head.endswith(")"):
        return False
    depth = 0
    for idx in range(len(head) - 1, -1, -1):
        if head[idx] == ")":
            depth += 1
        elif head[idx] == "(":
            depth -= 1
            if depth == 0:
                word = _OPERAND_WORD_RE.search(head[:idx].rstrip())
                return word is None or word.group(1) in {"return", "sizeof"}
    return False


class _ScopeBuilder:
    """Single sequential pass over one function body tracking ``{``, ``}`` and ``;``."""

    def __init__(self, source: CSourceIndex, span: FunctionSpan) -> None:
        self.source = source
        self.span = span
        self.text = source.code_text[span.body_start : span.body_end]
        self.scopes: dict[str, list[VarScope]] = {}
        self.blocks: list[tuple[int, list[VarScope]]] = []

    def line_at(self, rel_offset: int) -> int:
        return self.source.line_of_offset(self.span.body_start + rel_offset)

    def add(self, name: str, entry: VarScope) -> None:
        self.scopes.setdefault(name, []).append(entry)

    def build(self) -> dict[str, list[VarScope]]:
        span = self.span
        for param in span.params:
            self.add(
                param,
                VarScope(
                    decl_line=span.header_line,
                    has_init=True,
                    is_for_header=False,
                    block_start_line=span.header_line,
                    block_end_line=span.end_line,
                    first_assign_line=span.header_line,
                    is_param=True,
                ),
            )
        self._scan()
        self._track_first_assignments()
        return self.scopes

    # ---------------------------------------------------------------- pass 1
    def _scan(self) -> None:
        text = self.text
        n = len(text)
        paren = 0
        stmt_start = 0
        idx = 0
        while idx < n:
            ch = text[idx]
            if ch == "(":
                paren += 1
            elif ch == ")":
                paren = max(0, paren - 1)
            elif paren:
                pass
            elif ch == ";":
                self._on_statement(stmt_start, idx)
                stmt_start = idx + 1
            elif ch == "{":
                head = text[stmt_start:idx].strip()
                if (
                    head.endswith(("=", ","))
                    or _AGGREGATE_HEAD_RE.match(head)
                    or _opens_compound_literal(head)
                ):
                    # Brace initializer, aggregate definition or compound literal: part of
                    # the statement.
                    idx = _matching_close(text, idx, "{", "}") + 1
                    continue
                for_entries = self._for_header_entries(stmt_start, idx, terminator_line=None)
                self.blocks.append((self.line_at(idx), for_entries))
                stmt_start = idx + 1
            elif ch == "}":
                if self.blocks:
                    _, entries = self.blocks.pop()
                    end_line = self.line_at(idx)
                    for entry in entries:
                        entry.block_end_line = end_line
                stmt_start = idx + 1
            idx += 1

    def _for_header_entries(
        self, start: int, end: int, *, terminator_line: int | None
    ) -> list[VarScope]:
        segment = self.text[start:end]
        entries: list[VarScope] = []
        for match in _FOR_KEYWORD_RE.finditer(segment):
            open_idx = match.end() - 1
            close_idx = _matching_close(segment, open_idx, "(", ")")
            init_clause = segment[open_idx + 1 : close_idx].split(";", 1)[0]
            line = self.line_at(start + match.start())
            for decl in parse_declaration(init_clause):
                entry = VarScope(
                    decl_line=line,
                    has_init=decl.has_init,
                    is_for_header=True,
                    block_start_line=line,
                    block_end_line=terminator_line or self.span.end_line,
                    first_assign_line=line if decl.has_init else None,
                )
                self.add(decl.name, entry)
                entries.append(entry)
        return entries

    def _on_statement(self, start: int, end: int) -> None:
        raw = self.text[start:end]
        if _FOR_KEYWORD_RE.search(raw):
            # Brace-less loop body: the header variables die with this statement.
            self._for_header_entries(start, end, terminator_line=self.line_at(end))
            return
        stripped = raw.lstrip()
        if not stripped:
            return
        decl_line = self.line_at(start + (len(raw) - len(stripped)))
        stmt = _LEADING_LABEL_RE.sub("", stripped.strip())
        if _AGGREGATE_HEAD_RE.match(stmt.split("{", 1)[0]):
            while _NESTED_BRACES_RE.search(stmt):
                stmt = _NESTED_BRACES_RE.sub("", stmt)
        decls = parse_declaration(stmt)
        if not decls:
            return
        block_start, block_entries = self.blocks[-1] if self.blocks else (self.span.header_line, [])
        for decl in decls:
            entry = VarScope(
                decl_line=decl_line,
                has_init=decl.has_init,
                is_for_header=False,
                block_start_line=block_start,
                block_end_line=self.span.end_line,
                first_assign_line=decl_line if decl.has_init else None,
            )
            self.add(decl.name, entry)
            block_entries.append(entry)

    # ---------------------------------------------------------------- pass 2
    def _track_first_assignments(self) -> None:
        """Record where ``int x;`` style declarations first receive a value."""
        for line_no, line in enumerate(self.text.split("\n"), start=self.line_at(0)):
            for match in ASSIGNMENT_RE.finditer(line):
                self._mark_assigned(match.group(1), line_no, strictly_after=True)
            for match in MUTATION_RE.finditer(line):
                self._mark_assigned(match.group(1) or match.group(2), line_no)
            for match in ADDR_OF_RE.finditer(line):
                self._mark_assigned(match.group(1), line_no)

    def _mark_assigned(self, name: str, line: int, *, strictly_after: bool = False) -> None:
        for entry in self.scopes.get(name, ()):
            if entry.first_assign_line is not None:
                continue
            if line > entry.decl_line or (not strictly_after and line == entry.decl_line):
                entry.first_assign_line = line


def build_var_scopes(source: CSourceIndex, span: FunctionSpan) -> dict[str, list[VarScope]]:
    return _ScopeBuilder(source, span).build()


def _same_block(a: VarScope, b: VarScope) -> bool:
    return (a.block_start_line, a.block_end_line, a.is_for_header) == (
        b.block_start_line,
        b.block_end_line,
        b.is_for_header,
    )


class ScopeFilter:
    """Per-session visibility oracle with per-activation executed-line tracking."""

    def __init__(self, source: CSourceIndex, dwarf_lookup: DwarfDeclLookup | None = None) -> None:
        self.source = source
        self.dwarf_lookup = dwarf_lookup
        self._scopes: dict[str, dict[str, list[VarScope]]] = {}
        self._dwarf_cache: dict[str, Mapping[str, tuple[int, bool]]] = {}
        self._stack: list[str] = []
        self._executed: dict[int, set[int]] = {}

    # ------------------------------------------------------------------ state
    def sync_call_stack(self, call_stack: Sequence[str]) -> None:
        """Start fresh executed-line sets for every frame that is a new activation.

        ``call_stack`` is outermost-first. Frames are matched by position: the
        first depth where the function differs (and every deeper one) is new.
        """
        diverge = 0
        while (
            diverge < len(self._stack)
            and diverge < len(call_stack)
            and self._stack[diverge] == call_stack[diverge]
        ):
            diverge += 1
        # Returning into a known caller keeps its history (diverge == len(call_stack)).
        for depth in list(self._executed):
            if depth >= diverge:
                del self._executed[depth]
        self._stack = list(call_stack)

    def mark_executed(self, depth: int, line: int) -> None:
        if line > 0:
            self._executed.setdefault(depth, set()).add(line)

    def assume_executed_before(self, depth: int, func: str, line: int) -> None:
        """An activation entered out of sight (before a recording window opened) has no
        line history: assume every line of ``func`` before ``line`` ran. A variable shown
        too early can only make a block look reachable, never lost."""
        span = self.source.function_span(func, line)
        if span is None:
            return
        for earlier in range(span.header_line, min(line, span.end_line + 1)):
            self.mark_executed(depth, earlier)

    def executed_lines(self, depth: int) -> frozenset[int]:
        return frozenset(self._executed.get(depth, ()))

    # ------------------------------------------------------------------ queries
    def scopes_for(self, func: str, anchor_line: int = 0) -> dict[str, list[VarScope]]:
        cached = self._scopes.get(func)
        if cached is None:
            span = self.source.function_span(func, anchor_line)
            cached = build_var_scopes(self.source, span) if span else {}
            self._scopes[func] = cached
        return cached

    def declaration_lines(self, func: str, var: str) -> list[int]:
        return [e.decl_line for e in self.scopes_for(func).get(var, ())]

    def _dwarf(self, func: str) -> Mapping[str, tuple[int, bool]]:
        if self.dwarf_lookup is None:
            return {}
        cached = self._dwarf_cache.get(func)
        if cached is None:
            try:
                cached = self.dwarf_lookup(func)
            except LookupError:  # no answer here; a broken debugger still propagates
                return {}  # not cached: the query may succeed from another frame
            self._dwarf_cache[func] = cached
        return cached

    def is_hidden(self, func: str, var: str, line: int, depth: int, var_type: str = "") -> bool:
        """True when ``var`` must be omitted from the snapshot at ``line``."""
        name = var.rsplit(":", maxsplit=1)[-1].strip()
        executed = self._executed.get(depth, set())
        entries = self.scopes_for(func, line).get(name)

        if not entries:
            return self._hidden_by_dwarf(func, name, line, executed)

        if any(e.is_param for e in entries):
            return False

        in_block = [e for e in entries if e.block_start_line <= line <= e.block_end_line]
        if not in_block:
            return True
        started = [e for e in in_block if line >= e.decl_line]
        if not started:
            return True
        active = max(started, key=lambda e: (e.decl_line, e.block_start_line))
        decl_line = active.decl_line
        if any(_same_block(e, active) and e.decl_line != decl_line for e in in_block):
            # One block never declares a name twice: these are ``#if`` / ``#else`` branches,
            # and only DWARF knows which one was compiled.
            return self._hidden_by_dwarf(func, name, line, executed)

        is_fixed_array = "[" in var_type and not var_type.rstrip().endswith("*")
        if is_fixed_array:
            # Storage exists from block entry; a brace initializer must run first.
            return active.has_init and line == decl_line and decl_line not in executed

        if line == decl_line:
            if active.is_for_header:
                return decl_line not in executed
            return True

        if active.has_init or active.is_for_header:
            return False
        if active.first_assign_line is not None and line <= active.first_assign_line:
            return active.first_assign_line not in executed
        return False

    def _hidden_by_dwarf(self, func: str, name: str, line: int, executed: set[int]) -> bool:
        """The verdict of the DWARF declaration line alone (visible when there is none)."""
        dwarf = self._dwarf(func).get(name)
        if dwarf is None:
            return False
        d_line, is_arg = dwarf
        if is_arg or d_line <= 0:
            return False
        return line < d_line or (line == d_line and d_line not in executed)
