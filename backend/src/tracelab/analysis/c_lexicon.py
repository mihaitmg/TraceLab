"""Shared C lexical vocabulary: keyword sets, precompiled patterns and token helpers.

Nothing here knows about any particular program: these are properties of the C
language, libc, and the GDB/glibc runtime noise that must never be shown.
"""

from __future__ import annotations

import re

STANDARD_TYPEDEFS = frozenset(
    {"intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "wchar_t", "max_align_t"}
)
"""``<stdint.h>`` / ``<stddef.h>`` type names :data:`PRIMITIVE_TYPES` leaves out."""

C_SYNTAX_KEYWORDS = frozenset(
    {
        "auto", "break", "case", "char", "const", "continue", "default", "do",
        "double", "else", "enum", "extern", "float", "for", "goto", "if",
        "inline", "int", "long", "register", "restrict", "return", "short",
        "signed", "sizeof", "static", "struct", "switch", "typedef", "union",
        "unsigned", "void", "volatile", "while", "_Bool", "bool", "size_t",
        "ssize_t", "int8_t", "int16_t", "int32_t", "int64_t",
        "uint8_t", "uint16_t", "uint32_t", "uint64_t", "NULL", "true", "false",
        "ptrdiff_t", *STANDARD_TYPEDEFS,
    }
)  # fmt: skip

C_TYPE_MODIFIERS = frozenset(
    {
        "const", "volatile", "unsigned", "signed", "short", "long", "struct",
        "enum", "union", "static", "register", "auto", "restrict",
    }
)  # fmt: skip

C_CONTROL_KEYWORDS = frozenset(
    {"if", "for", "while", "switch", "return", "sizeof", "typeof", "else", "case"}
)

STATEMENT_KEYWORDS = ("return", "if", "while", "switch", "case", "goto", "else", "for", "do")

STDLIB_FUNCTIONS = frozenset(
    {
        "malloc", "calloc", "realloc", "free",
        "printf", "fprintf", "sprintf", "snprintf", "vprintf", "vfprintf",
        "scanf", "fscanf", "sscanf",
        "puts", "fputs", "putchar", "putc", "fputc", "getchar", "getc", "fgetc", "fgets",
        "memcpy", "memmove", "memset", "memcmp", "memchr",
        "strlen", "strcpy", "strncpy", "strcat", "strncat", "strcmp", "strncmp", "strchr",
        "strstr", "atoi", "atol", "atof", "strtol", "strtoul", "strtod",
        "abs", "labs", "llabs", "rand", "srand", "time", "clock",
        "exit", "abort", "assert", "__assert_fail", "perror", "qsort", "bsearch",
    }
)  # fmt: skip

SYSTEM_RUNTIME_SUBSTRINGS = (
    "unwind_buf",
    "cancel_jmp_buf",
    "pthread",
    "__libc",
    "_io_",
    "_dl_",
    "not_first_call",
    "__pretty_function__",
    "__func__",
    "__function__",
)

PRIMITIVE_TYPES = frozenset(
    {
        "int", "long", "short", "char", "float", "double",
        "unsigned int", "unsigned long", "unsigned char", "unsigned short",
        "signed int", "signed long", "signed char", "signed short",
        "long long", "unsigned long long", "signed long long",
        "int8_t", "int16_t", "int32_t", "int64_t",
        "uint8_t", "uint16_t", "uint32_t", "uint64_t",
        "size_t", "ssize_t", "ptrdiff_t", "bool", "_Bool",
    }
)  # fmt: skip

CHARACTER_TYPES = frozenset({"char", "signed char", "unsigned char"})
"""Element types of C strings: a ``char *`` is text unless the program indexes it."""

IDENT = r"[a-zA-Z_][a-zA-Z0-9_]*"
C_IDENT_RE = re.compile(rf"\b({IDENT})\b")
CALL_SITE_RE = re.compile(rf"\b({IDENT})\s*\(")
LOOP_KEYWORD_RE = re.compile(r"\b(?:for|while|do|goto)\b")
"""A keyword that can run the rest of a line (or a jump target) more than once."""
FREE_CALL_RE = re.compile(r"\bfree\s*\(\s*([a-zA-Z_][a-zA-Z0-9_\->\.\[\]]*)\s*\)")
INT_LITERAL_RE = re.compile(r"^-?\d+$")
INNER_BRACKET_RE = re.compile(r"\[([^\]]+)\]")
FOR_HEADER_RE = re.compile(r"\bfor\s*\(([^;]*);([^;]*);([^\)]*)\)")
ASSIGNMENT_RE = re.compile(rf"\b({IDENT})\s*(?:\+|-|\*|/)?=(?!=)\s*([^;]+);")
MUTATION_RE = re.compile(rf"(?:\+\+|--)\s*({IDENT})|({IDENT})\s*(?:\+\+|--|\+=|-=)")
ADDR_OF_RE = re.compile(rf"&\s*({IDENT})\b")
BOUND_LT_RE = re.compile(rf"<\s*({IDENT})\b")
MINUS_ONE_RE = re.compile(rf"\b{IDENT}\s*=\s*({IDENT})\s*-\s*1\b")

_COMMENT_OR_LITERAL_RE = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'",
    re.DOTALL,
)
_SIDE_EFFECT_RE = re.compile(
    r"\+\+|--|(?:<<|>>)=|(?<![=!<>])=(?!=)"
    rf"|\b(?!sizeof\b){IDENT}\s*\(|\]\s*\(|\(\s*\*+\s*{IDENT}[^()]*\)\s*\("
)
"""Increments, (compound) assignments, and calls: by name, ``fns[i](x)``, ``(*fp)(x)``.
``(T)(x)`` may be a cast and is let through: GDB itself is told never to call functions."""


def strip_comments_and_literals(text: str) -> str:
    """Blank comments and string/char literals while preserving every newline.

    Line numbers in the result match the input exactly, so the cleaned text can
    be indexed with the 1-based line numbers GDB reports.
    """

    def blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return _COMMENT_OR_LITERAL_RE.sub(blank, text)


def extract_identifiers(expr: str) -> set[str]:
    """Variable-like identifiers in ``expr`` (keywords and call targets excluded)."""
    return set(extract_ordered_identifiers(expr))


def extract_ordered_identifiers(expr: str) -> list[str]:
    out: list[str] = []
    for match in C_IDENT_RE.finditer(expr):
        token = match.group(1)
        if token in C_SYNTAX_KEYWORDS or token in out:
            continue
        if expr[match.end() :].lstrip().startswith("("):
            continue
        out.append(token)
    return out


def is_side_effect_free(expr: str) -> bool:
    """True when evaluating ``expr`` in the inferior cannot call or mutate anything."""
    return not _SIDE_EFFECT_RE.search(expr)


def leaf_name(expr: str) -> str:
    """``fn#2:graph->adj`` -> ``adj``; strips frame qualifiers and member paths."""
    return (
        expr.rsplit(":", maxsplit=1)[-1]
        .rsplit("->", maxsplit=1)[-1]
        .rsplit(".", maxsplit=1)[-1]
        .strip()
    )


def base_name(expr: str) -> str:
    """``fn#2:graph->adj[3]`` -> ``graph``; the root identifier of an access path."""
    return (
        expr.rsplit(":", maxsplit=1)[-1].split("[", 1)[0].split("->", 1)[0].split(".", 1)[0].strip()
    )


def is_system_or_runtime_symbol(var_name: str, var_type: str = "") -> bool:
    """glibc/pthread/compiler-generated symbols that must never be visualised."""
    if not var_name or "@" in var_name:
        return True
    name = var_name.rsplit(":", maxsplit=1)[-1].strip()
    if not name or name.startswith("_"):
        return True
    combined = f"{name} {var_type}".lower()
    return any(noise in combined for noise in SYSTEM_RUNTIME_SUBSTRINGS)
