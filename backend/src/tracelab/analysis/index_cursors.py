"""Syntactically proven array subscript cursors.

A scalar is shown as an index badge on an array only when the source proves it
is used to index that array: it appears inside a subscript chain or a
``*(p + i)`` offset, drives a ``for`` loop over a function that touches the
array, or is assigned from / into such a variable. Variable names never matter.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from tracelab.analysis.c_lexicon import (
    ASSIGNMENT_RE,
    C_SYNTAX_KEYWORDS,
    FOR_HEADER_RE,
    INNER_BRACKET_RE,
    MUTATION_RE,
    extract_identifiers,
    leaf_name,
)
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext

PROPAGATION_PASSES = 2


class IndexCursorAnalyzer:
    def __init__(self, source: CSourceIndex) -> None:
        self.source = source
        self._proven: dict[tuple[str, str], frozenset[str]] = {}
        self._field_cursors: dict[str, frozenset[str]] = {}

    def proven_indices(self, func: str, array_name: str, anchor_line: int = 0) -> frozenset[str]:
        key = (func, array_name.strip())
        cached = self._proven.get(key)
        if cached is None:
            body = self.source.function_body(func, anchor_line)
            cached = _prove_indices(body, array_name.strip()) if body else frozenset()
            self._proven[key] = cached
        return cached

    def field_subscript_cursors(self, field: str) -> frozenset[str]:
        """Identifiers used anywhere as ``->field[...]`` / ``.field[...]`` subscripts."""
        cached = self._field_cursors.get(field)
        if cached is None:
            sub_re = re.compile(rf"(?:->|\.)\s*{re.escape(field)}\s*\[([^\]]+)\]")
            found: set[str] = set()
            for match in sub_re.finditer(self.source.clean_text):
                found |= extract_identifiers(match.group(1))
            cached = frozenset(found)
            self._field_cursors[field] = cached
        return cached

    def active_indices(
        self,
        ctx: StopContext,
        array_name: str,
        scalars: Mapping[str, int],
        array_len: int,
    ) -> dict[str, int]:
        """Proven cursors present in ``scalars`` with a value in ``[-1, array_len)``."""
        if not array_name or array_len <= 0:
            return {}
        proven = self.proven_indices(ctx.func, array_name, ctx.line)
        if not proven:
            for caller in ctx.callers:
                proven = self.proven_indices(caller, array_name)
                if proven:
                    break
        return {
            name: value
            for name, value in scalars.items()
            if name in proven and -1 <= value < array_len
        }

    def struct_buffer_indices(
        self,
        ctx: StopContext,
        *,
        owner: str,
        field: str,
        sister_scalars: Mapping[str, int],
        frame_scalars: Mapping[str, int],
        array_len: int,
    ) -> dict[str, int]:
        """Cursors for an embedded/heap buffer reached through ``owner->field``."""
        proven_fields = self.field_subscript_cursors(field)
        active = {
            name: value
            for name, value in sister_scalars.items()
            if name in proven_fields and -1 <= value < array_len
        }
        for name, value in self.active_indices(
            ctx, f"{owner}->{field}", frame_scalars, array_len
        ).items():
            active.setdefault(name, value)
        return active


def _prove_indices(body: str, array_name: str) -> frozenset[str]:
    esc_full = re.escape(array_name)
    esc_leaf = re.escape(leaf_name(array_name))
    owner_tokens = set(array_name.replace("->", ".").split("."))
    target = rf"(?:{esc_full}|\b{esc_leaf})"

    chain_re = re.compile(rf"{target}((?:\s*\[[^\]]+\])+)")
    arith_re = re.compile(
        rf"\*\s*\(\s*(?:{target}\s*[\+\-]\s*([^\)]+)|([^\)]+?)\s*\+\s*{target})\s*\)"
    )

    proven: set[str] = set()
    direct_subscript: set[str] = set()
    for match in chain_re.finditer(body):
        for sub in INNER_BRACKET_RE.finditer(match.group(1)):
            idents = extract_identifiers(sub.group(1))
            direct_subscript |= idents
            proven |= idents - owner_tokens
    for match in arith_re.finditer(body):
        proven |= extract_identifiers(match.group(1) or match.group(2) or "") - owner_tokens

    if re.search(rf"{target}\b", body):
        for match in FOR_HEADER_RE.finditer(body):
            induction = extract_identifiers(match.group(2)) & extract_identifiers(match.group(3))
            proven |= induction - owner_tokens

    assignments: list[tuple[str, set[str]]] = []
    for match in ASSIGNMENT_RE.finditer(body):
        lhs, rhs = match.group(1), match.group(2).strip()
        if lhs in C_SYNTAX_KEYWORDS or lhs in owner_tokens:
            continue
        if chain_re.search(rhs) or arith_re.search(rhs):
            continue  # ``x = a[i]`` loads a value; it does not make ``x`` an index
        assignments.append((lhs, extract_identifiers(rhs) - owner_tokens))

    for _ in range(PROPAGATION_PASSES):
        newly: set[str] = set()
        for lhs, rhs_idents in assignments:
            if not rhs_idents:
                continue
            if lhs in proven:
                newly |= rhs_idents
            elif rhs_idents & proven:
                newly.add(lhs)
        proven |= newly

    mutated = {lhs for lhs, _ in assignments}
    for match in MUTATION_RE.finditer(body):
        name = match.group(1) or match.group(2)
        if name:
            mutated.add(name)

    return frozenset(v for v in proven if v in direct_subscript or v in mutated)
