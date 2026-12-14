"""Line-addressable index over the traced C translation unit.

Built once per session from the user's source text. It provides the cleaned
(comment/literal-free) view used by every syntactic analyzer, the set of user
identifiers, function spans found by a brace-depth scan, per-line ``free(expr)``
call sites, and the per-line "contains a user call" hint used by the stepper.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from functools import cached_property

from tracelab.analysis.c_lexicon import (
    C_CONTROL_KEYWORDS,
    C_IDENT_RE,
    C_SYNTAX_KEYWORDS,
    CALL_SITE_RE,
    FREE_CALL_RE,
    IDENT,
    STDLIB_FUNCTIONS,
    base_name,
    is_system_or_runtime_symbol,
    strip_comments_and_literals,
)
from tracelab.analysis.declarations import parse_parameter_names
from tracelab.analysis.evaluation_guards import matching, statement_end
from tracelab.analysis.heap_effects import calls_through_expression

_FUNCTION_MACRO_RE = re.compile(
    rf"^[ \t]*#[ \t]*define[ \t]+({IDENT})\(([^)]*)\)((?:[^\n]*\\\n)*[^\n]*)", re.MULTILINE
)
_FOR_RE = re.compile(r"\bfor\s*\(")
_MAX_CONTINUATION_LINES = 16
"""How far :meth:`CSourceIndex.statement_text` follows a call's open parenthesis, and
:meth:`CSourceIndex.enclosing_statement` a statement, in each direction."""
_PREPROCESSOR_RE = re.compile(r"^[ \t]*#(?:[^\n]*\\\n)*[^\n]*", re.MULTILINE)


def _blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


_DECLARED_FUNCTION = rf"({IDENT})\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)\s*"
_FUNC_HEADER_RE = re.compile(rf"{_DECLARED_FUNCTION}$")
_NESTED_FUNC_HEADER_RE = re.compile(
    rf"\(\s*\*[\s*]*{_DECLARED_FUNCTION}\)\s*[(\[].*[)\]]\s*$", re.DOTALL
)
"""``int (*pick(void))(int)``: a function returning a pointer to a function or to rows."""


@dataclass(frozen=True, slots=True)
class FunctionSpan:
    name: str
    header_line: int
    """Line holding the function name in its definition."""
    end_line: int
    """Line holding the closing brace."""
    params: tuple[str, ...]
    body_start: int
    """Offset of the opening ``{`` in :attr:`CSourceIndex.clean_text`."""
    body_end: int
    """Offset one past the closing ``}``."""

    def contains(self, line: int) -> bool:
        return self.header_line <= line <= self.end_line


def unix_newlines(text: str) -> str:
    """``text`` with every line break gcc counts (``\r\n``, a lone ``\r``) as ``\n``.

    Line numbers are unchanged; offsets only compare with other text derived from it.
    """
    return text.replace("\r\n", "\n").replace("\r", "\n")


def source_lines(text: str) -> list[str]:
    """The lines of a source text as gcc numbers them, from 1 by their position plus one.

    A final newline ends the last line. ``str.splitlines`` also breaks on form feeds and
    Unicode separators, which are plain characters to gcc.
    """
    lines = unix_newlines(text).split("\n")
    return lines if lines[-1] else lines[:-1]


class CSourceIndex:
    def __init__(self, text: str) -> None:
        text = unix_newlines(text)
        self.raw_lines: list[str] = ["", *source_lines(text)]
        self.clean_text: str = strip_comments_and_literals(text)
        self.code_text: str = _PREPROCESSOR_RE.sub(_blank, self.clean_text)
        """:attr:`clean_text` with preprocessor directives blanked (offsets preserved)."""
        self.clean_lines: list[str] = [
            "",
            *(line.strip() for line in self.clean_text.split("\n")),
        ]
        self._newlines = [m.start() for m in re.finditer("\n", self.clean_text)]

        self.identifiers: frozenset[str] = frozenset(
            tok for tok in C_IDENT_RE.findall(self.clean_text) if tok not in C_SYNTAX_KEYWORDS
        )
        self.functions: dict[str, FunctionSpan] = self._scan_functions()
        self.function_macros: dict[str, str] = {
            m.group(1): m.group(3).replace("\\\n", " ").strip()
            for m in _FUNCTION_MACRO_RE.finditer(self.clean_text)
        }
        """Function-like macros (``#define MAX(a, b) …``): name -> replacement text."""

        self._free_exprs: dict[int, tuple[str, ...]] = {}
        self._user_call_lines: set[int] = set()
        for line_no, line in enumerate(self.clean_lines):
            if "free" in line:
                exprs = tuple(m.group(1).strip() for m in FREE_CALL_RE.finditer(line))
                if exprs:
                    self._free_exprs[line_no] = exprs
            if "(" in line and self._line_has_user_call(line):
                self._user_call_lines.add(line_no)

        self._code_lines: list[str] = ["", *(ln.strip() for ln in self.code_text.split("\n"))]
        self._statements: dict[int, str] = {}
        self._enclosing: dict[int, str] = {}
        self._loop_bodies: dict[int, range] = {}
        self._valid_symbol_cache: dict[tuple[str, str], bool] = {}
        self._body_cache: dict[str, str] = {}

    # ------------------------------------------------------------------ queries
    @property
    def line_count(self) -> int:
        return len(self.raw_lines) - 1

    def line_of_offset(self, offset: int) -> int:
        return bisect_right(self._newlines, offset - 1) + 1

    def clean_line(self, line: int) -> str:
        return self.clean_lines[line] if 0 < line < len(self.clean_lines) else ""

    def statement_text(self, line: int) -> str:
        """``line``, joined with the lines a call it leaves open continues on."""
        cached = self._statements.get(line)
        if cached is None:
            parts = [self.clean_line(line)]
            depth = parts[0].count("(") - parts[0].count(")")
            last = min(line + _MAX_CONTINUATION_LINES, len(self.clean_lines) - 1)
            for more in self.clean_lines[line + 1 : last + 1] if depth > 0 else ():
                parts.append(more)
                depth += more.count("(") - more.count(")")
                if depth <= 0:
                    break
            cached = self._statements[line] = "\n".join(parts)
        return cached

    def enclosing_statement(self, line: int) -> str:
        """``line`` with the lines around it that belong to the same statement.

        A statement runs from the line after the previous ``;``, ``{`` or ``}`` to the line
        ending with the next one; blank lines and directives are left out. The debugger may
        stop on any of these lines (``buf[0]`` / ``= blk;``), and none reads alone.
        """
        if not 0 < line < len(self._code_lines):
            return ""
        cached = self._enclosing.get(line)
        if cached is None:
            lines = self._code_lines
            first, last = self._statement_start(line), line
            limit = min(line + _MAX_CONTINUATION_LINES, len(lines) - 1)
            while last < limit and not lines[last].endswith((";", "{", "}")):
                last += 1
            cached = "\n".join(text for text in lines[first : last + 1] if text)
            self._enclosing[line] = cached
        return cached

    def statement_before(self, line: int) -> str:
        """The part of the statement around ``line`` written on earlier lines."""
        if not 0 < line < len(self._code_lines):
            return ""
        earlier = self._code_lines[self._statement_start(line) : line]
        return "\n".join(text for text in earlier if text)

    def loop_body_lines(self, line: int) -> range:
        """The lines below ``line`` that belong to the body of the ``for`` written on it."""
        cached = self._loop_bodies.get(line)
        if cached is None:
            cached = self._loop_bodies[line] = self._find_loop_body(line)
        return cached

    def _find_loop_body(self, line: int) -> range:
        start = self._newlines[line - 2] + 1 if line > 1 else 0
        stop = self._newlines[line - 1] if line <= len(self._newlines) else len(self.code_text)
        loop = _FOR_RE.search(self.code_text, start, stop)
        if loop is None:
            return range(0)
        body = matching(self.code_text, loop.end() - 1) + 1
        end = statement_end(self.code_text, body)
        return range(line + 1, self.line_of_offset(max(end - 1, start)) + 1)

    def _statement_start(self, line: int) -> int:
        first = line
        while first > max(1, line - _MAX_CONTINUATION_LINES):
            if self._code_lines[first - 1].endswith((";", "{", "}")):
                break
            first -= 1
        return first

    def free_exprs(self, line: int) -> tuple[str, ...]:
        return self._free_exprs.get(line, ())

    def has_user_call(self, line: int) -> bool:
        """True when ``line`` calls something that is not libc or a C keyword, or calls
        through a pointer, which may hold a user function."""
        return line in self._user_call_lines

    @property
    def defined_functions(self) -> frozenset[str]:
        return frozenset(self.functions)

    @cached_property
    def file_scope_names(self) -> frozenset[str]:
        """Names written outside every brace, functions defined here left out: the file's
        variables, with the types and prototypes its declarations mention."""
        outside: list[str] = []
        depth = start = 0
        for brace in re.finditer(r"[{}]", self.code_text):
            if depth == 0:
                outside.append(self.code_text[start : brace.start()])
            depth = depth + 1 if brace.group() == "{" else max(0, depth - 1)
            start = brace.end()
        if depth == 0:
            outside.append(self.code_text[start:])
        names = {name for text in outside for name in C_IDENT_RE.findall(text)}
        return frozenset(names - C_SYNTAX_KEYWORDS - self.defined_functions)

    def function_at_line(self, line: int) -> FunctionSpan | None:
        for span in self.functions.values():
            if span.contains(line):
                return span
        return None

    def function_span(self, name: str, anchor_line: int = 0) -> FunctionSpan | None:
        span = self.functions.get(name)
        if span is not None:
            return span
        return self.function_at_line(anchor_line) if anchor_line > 0 else None

    def function_body(self, name: str, anchor_line: int = 0) -> str:
        """Cleaned function body text from its opening ``{`` through its ``}``."""
        span = self.function_span(name, anchor_line)
        if span is None:
            return ""
        body = self._body_cache.get(span.name)
        if body is None:
            body = self.clean_text[span.body_start : span.body_end]
            self._body_cache[span.name] = body
        return body

    def is_valid_user_symbol(self, var_name: str, var_type: str = "") -> bool:
        key = (var_name, var_type)
        cached = self._valid_symbol_cache.get(key)
        if cached is None:
            cached = not is_system_or_runtime_symbol(var_name, var_type) and (
                not self.identifiers or base_name(var_name) in self.identifiers
            )
            self._valid_symbol_cache[key] = cached
        return cached

    # ------------------------------------------------------------------ internals
    def _line_has_user_call(self, line: str) -> bool:
        return calls_through_expression(line) or any(
            self._is_user_callee(m.group(1)) for m in CALL_SITE_RE.finditer(line)
        )

    def _is_user_callee(self, name: str) -> bool:
        if name in C_CONTROL_KEYWORDS or name in C_SYNTAX_KEYWORDS or name in STDLIB_FUNCTIONS:
            return False
        return not self.identifiers or name in self.identifiers

    def _scan_functions(self) -> dict[str, FunctionSpan]:
        """Find every function definition at brace depth 0."""

        text = self.code_text
        spans: dict[str, FunctionSpan] = {}
        depth = 0
        segment_start = 0
        open_name: str | None = None
        open_header = 0
        open_params: tuple[str, ...] = ()
        open_body = 0

        for idx, ch in enumerate(text):
            if ch == "{":
                if depth == 0:
                    declared = text[segment_start:idx]
                    header = _FUNC_HEADER_RE.search(declared) or _NESTED_FUNC_HEADER_RE.search(
                        declared
                    )
                    if header and header.group(1) not in C_SYNTAX_KEYWORDS:
                        open_name = header.group(1)
                        open_header = self.line_of_offset(segment_start + header.start(1))
                        open_params = tuple(parse_parameter_names(header.group(2)))
                        open_body = idx
                    else:
                        open_name = None
                depth += 1
            elif ch == "}":
                depth = max(0, depth - 1)
                if depth == 0:
                    if open_name is not None and open_name not in spans:
                        spans[open_name] = FunctionSpan(
                            name=open_name,
                            header_line=open_header,
                            end_line=self.line_of_offset(idx),
                            params=open_params,
                            body_start=open_body,
                            body_end=idx + 1,
                        )
                    open_name = None
                    segment_start = idx + 1
            elif ch == ";" and depth == 0:
                segment_start = idx + 1
        return spans
