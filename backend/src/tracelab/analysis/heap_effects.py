"""Pure per-line facts about heap effects the trace cannot see coming.

The allocator journal observes every ``malloc`` / ``free`` the program makes, so
the ledger's accounting needs no source analysis. What the trace still cannot see
is *where* pointers are kept: these helpers recognise lines that start a thread
(whose stack is never inspected), sources that declare thread-local variables,
values handed to library calls, and lines that may write heap memory, so cached
raw block contents are dropped.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache

from tracelab.analysis.c_lexicon import (
    C_CONTROL_KEYWORDS,
    C_SYNTAX_KEYWORDS,
    CALL_SITE_RE,
    IDENT,
)
from tracelab.analysis.memory_writes import writes_through_pointer
from tracelab.contracts.protocol import TraceMode

READ_ONLY_LIBC = frozenset(
    {"printf", "puts", "putchar", "fprintf", "strlen", "strcmp", "strncmp", "memcmp", "abs", "labs"}
)
"""libc calls that never write user memory (``c_lexicon`` lists no ``<math.h>`` function)."""

THREAD_SPAWNING_CALLS = frozenset({"pthread_create", "thrd_create"})
"""libc calls that start a thread: its stack may hold the only pointer to a block."""
NEVER_RELEASES = READ_ONLY_LIBC | frozenset(
    {
        "malloc", "calloc", "memcpy", "memmove", "memset", "strcpy", "strncpy", "strcat",
        "strncat", "sprintf", "snprintf", "strchr", "strrchr", "strstr", "atoi", "atol",
        "scanf", "sscanf", "fscanf", "strtol", "strtoul", "strtoll", "strtoull", "strtod",
        "strtof", "fgets", "fread", "fwrite", "time", "gettimeofday", "isalpha", "isdigit",
        "isspace", "isalnum", "isupper", "islower", "toupper", "tolower",
    }
)  # fmt: skip
"""libc calls that never free or reallocate memory they are handed (directly or via ``&p``)."""

NEVER_RETAINS = NEVER_RELEASES | frozenset(
    {
        "free", "realloc", "reallocarray", "aligned_alloc", "posix_memalign", "strdup",
        "strndup", "getline", "getdelim", "asprintf", "vasprintf", "realpath", "fputs",
        "fputc", "putc", "fflush", "qsort", "bsearch", "memchr", "strtok_r", "setenv",
        "getenv", "fopen", "fclose", "fgetc", "getc", "feof", "ferror", "perror", "strspn",
        "strcspn", "strpbrk", "exit", "abort", "assert", "strnlen", "strcasecmp",
        "strncasecmp", "strcoll", "atof", "llabs", "div", "srand", "rand", "time", "clock",
        "sleep", "usleep", "read", "write", "close", "getchar", "vprintf", "vfprintf",
        "vsnprintf", "vsprintf", "isxdigit", "ispunct", "isprint", "iscntrl", "isgraph",
        "isblank", "sqrt", "cbrt", "pow", "fabs", "floor", "ceil", "round", "trunc", "fmod",
        "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "exp", "log", "log2", "log10",
        "hypot", "fmin", "fmax", "pthread_join", "pthread_mutex_lock", "pthread_mutex_unlock",
        "sem_wait", "sem_post",
    }
)  # fmt: skip
"""The closed list of libc calls known never to keep a pointer they are handed after
they return. Any other library call may (``putenv``, ``setvbuf``, ``tsearch``,
``argz_*``, ``envz_*``): the blocks it is handed are pinned, never judged."""

RUNS_A_CALLBACK = frozenset({"qsort", "bsearch"})
"""Calls of :data:`NEVER_RETAINS` that run user code: what they are handed is never kept,
but the callback may hand memory to a library while no stop sees it."""

_PAREN_CALLEE_RE = re.compile(r"\(([^()]*)\)\s*\(")
_SUBSCRIPT_CALLEE_RE = re.compile(r"\]\s*\(")
_MEMBER_CALLEE_RE = re.compile(rf"(?:->|\.)\s*{IDENT}\s*\(")
_TYPE_WORDS = frozenset(
    {
        "char", "short", "int", "long", "float", "double", "void", "signed", "unsigned",
        "const", "volatile", "struct", "union", "enum", "size_t", "ssize_t", "_Bool",
    }
)  # fmt: skip
_CAST_RE = re.compile(rf"^(?:{IDENT}\s+)*{IDENT}\s*\**$")


def _is_cast(inside: str) -> bool:
    """``(int)(x)`` / ``(char *)(p)``: a parenthesised type, not a callee."""
    inside = inside.strip()
    if not inside or not _CAST_RE.match(inside):
        return False
    words = re.findall(IDENT, inside)
    return inside.endswith("*") or any(w in _TYPE_WORDS for w in words)


def calls_through_expression(line_text: str) -> bool:
    """True when a call's callee is an expression: ``(*fp)(p)``, ``ops[i](x)``, ``s->fn(x)``.

    Where such a call lands cannot be known from the source, so it may write the heap or
    hand memory to a library that retains it.
    """
    for match in _PAREN_CALLEE_RE.finditer(line_text):
        if not _is_cast(match.group(1)):
            return True
    return bool(_SUBSCRIPT_CALLEE_RE.search(line_text) or _MEMBER_CALLEE_RE.search(line_text))


_THREAD_LOCAL_RE = re.compile(r"\b(?:_Thread_local|__thread|thread_local)\b")


def declares_thread_locals(clean_source: str) -> bool:
    """The source (comments and literals blanked) declares a thread-local variable.

    Thread-local storage lives outside ``.data`` / ``.bss`` and the frames, so a
    pointer kept there is a root no scan reads.
    """
    return bool(_THREAD_LOCAL_RE.search(clean_source))


def count_calls(line_text: str, function: str) -> int:
    """How many times ``function`` is called by name on the line."""
    return len(re.findall(rf"\b{re.escape(function)}\s*\(", line_text))


@lru_cache(maxsize=4096)
def may_mutate_heap(line_text: str, user_functions: frozenset[str], mode: TraceMode) -> bool:
    """True when running ``line_text`` (best: its whole statement) may change the contents
    of a heap block.

    Writes through a pointer, allocations and ``free`` do; so does any
    call the trace does not step through: a user function in ``over`` mode, a call
    through an expression, or a function other than a read-only libc one.
    """
    if writes_through_pointer(line_text) or calls_through_expression(line_text):
        return True
    for match in CALL_SITE_RE.finditer(line_text):
        name = match.group(1)
        if name in C_CONTROL_KEYWORDS or name in C_SYNTAX_KEYWORDS or name in READ_ONLY_LIBC:
            continue
        if mode == "into" and name in user_functions:
            continue
        return True
    return False


@dataclass(frozen=True, slots=True)
class RetainedArgument:
    """An argument handed to a library call that may keep it after returning."""

    callee: str
    """The receiving call (``""``: a call through an expression)."""
    expression: str
    """The argument as written, or a name it reads when the argument has side effects."""
    computed: bool
    """The value is a call result (``tsearch(strdup(k), ...)``): it has no name to read."""


_PSEUDO_CALLS = frozenset(
    {
        "__attribute__", "__extension__", "__typeof__", "typeof", "__asm__", "asm",
        "_Alignas", "_Alignof", "alignof", "_Static_assert", "static_assert", "_Generic",
    }
)  # fmt: skip
"""Keywords and compiler extensions written like calls (``__attribute__((constructor))``)."""

_OPERAND_KEYWORDS = _PSEUDO_CALLS | {"if", "for", "while", "switch", "sizeof"}
"""Keywords that own the parenthesis after them: what follows it is another expression."""

RELEASING_THROUGH_ADDRESS = ("argz_", "envz_")
"""libc families that may ``realloc`` / ``free`` ``*p`` inside libc when handed ``&p``:
the journal never sees it, so a tracked block handed that way leaves the ledger inexact."""

_LITERAL_RE = re.compile(r"^(?:[0-9][\w.]*|''|\"\"|NULL)$")
_SCALAR_RESULT_RE = re.compile(r"==|!=|<=|>=|&&|\|\||(?<![-<])<(?!<)|(?<![->])>(?!>)|^!|^sizeof\b")
"""An argument whose value is a truth value or a size: it carries no pointer."""
_SIDE_EFFECT_RE = re.compile(r"\+\+|--|(?<![=!<>])=(?!=)")
_NAME_PATH_RE = re.compile(rf"{IDENT}(?:\s*(?:->|\.)\s*{IDENT})*")


def _arguments(text: str, open_paren: int) -> list[str] | None:
    """Top-level arguments of the call whose ``(`` is at ``open_paren`` (``None``: unclosed)."""
    depth, start, args = 0, open_paren + 1, []
    for i in range(open_paren, len(text)):
        char = text[i]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                args.append(text[start:i].strip())
                return [a for a in args if a]
        elif char == "," and depth == 1:
            args.append(text[start:i].strip())
            start = i + 1
    return None


def _group_start(text: str, close: int) -> int | None:
    """Index of the ``(`` matching the ``)`` at ``close``."""
    depth = 0
    for i in range(close, -1, -1):
        if text[i] == ")":
            depth += 1
        elif text[i] == "(":
            depth -= 1
            if depth == 0:
                return i
    return None


def _callee_at(text: str, open_paren: int) -> str | None:
    """The callee of the ``(`` at ``open_paren``: a name, ``""`` for an expression (a
    struct member, ``(*fp)``, ``ops[i]``, the result of another call), ``None`` when the
    parenthesis groups, casts or belongs to a keyword."""
    before = text[:open_paren].rstrip()
    match = re.search(rf"({IDENT})$", before)
    if match is not None:
        name = match.group(1)
        keyword = name in C_CONTROL_KEYWORDS or name in C_SYNTAX_KEYWORDS or name in _PSEUDO_CALLS
        if keyword:
            return None
        return "" if before[: match.start()].rstrip().endswith((".", "->")) else name
    if before.endswith("]"):
        return ""
    if before.endswith(")"):
        start = _group_start(before, len(before) - 1)
        if start is None:
            return None
        if _callee_at(before, start) is not None:
            return ""  # ``pick()(s)``: the first call returned the callee
        head = re.search(rf"({IDENT})$", before[:start].rstrip())
        if head is not None and head.group(1) in _OPERAND_KEYWORDS:
            return None  # ``if (x) (s)``
        return None if _is_cast(before[start + 1 : -1]) else ""
    return None


def transparent_macros(macros: Mapping[str, str], user_functions: frozenset[str]) -> frozenset[str]:
    """Function-like macros whose expansion hands nothing to a retaining library call,
    through other macros too: their "calls" are expanded code (``MAX(a, b)``)."""
    transparent = frozenset(macros)
    while True:
        skipped = user_functions | transparent
        kept = frozenset(n for n in transparent if not retained_by_library(macros[n], skipped))
        if kept == transparent:
            return transparent
        transparent = kept


@lru_cache(maxsize=4096)
def library_calls(
    text: str, user_functions: frozenset[str]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """``(callee, arguments)`` of every closed call in ``text`` that is not a user function
    (nor any other name in ``user_functions``, such as a transparent macro)."""
    calls: list[tuple[str, tuple[str, ...]]] = []
    for i, char in enumerate(text):
        if char != "(":
            continue
        callee = _callee_at(text, i)
        if callee is None or callee in user_functions:
            continue
        args = _arguments(text, i)
        if args is not None:
            calls.append((callee, tuple(args)))
    return tuple(calls)


def _read_paths(arg: str) -> list[str]:
    """Name paths ``arg`` reads (``p``, ``s->buf``), called functions and keywords skipped."""
    paths: list[str] = []
    for match in _NAME_PATH_RE.finditer(arg):
        root = re.match(IDENT, match.group(0))
        if root is None or root.group(0) in C_SYNTAX_KEYWORDS | C_CONTROL_KEYWORDS:
            continue
        if not arg[match.end() :].lstrip().startswith("("):
            paths.append(re.sub(r"\s+", "", match.group(0)))
    return paths


def _has_call(arg: str) -> bool:
    return any(_callee_at(arg, m.end() - 1) is not None for m in CALL_SITE_RE.finditer(arg))


@lru_cache(maxsize=4096)
def retained_by_library(text: str, user_functions: frozenset[str]) -> tuple[RetainedArgument, ...]:
    """Arguments of library calls outside :data:`NEVER_RETAINS` (literals skipped).

    ``putenv(s)`` retains ``s``; ``tsearch(strdup(k), &root, cmp)`` retains a computed
    value (plus the names it reads), ``&root`` and ``cmp``. An argument with side
    effects (``p++``) is never evaluated: the names it reads are listed instead.
    """
    retained: list[RetainedArgument] = []
    for callee, args in library_calls(text, user_functions):
        if callee in NEVER_RETAINS:
            continue
        for arg in args:
            if _LITERAL_RE.match(arg) or _SCALAR_RESULT_RE.search(arg):
                continue
            computed = _has_call(arg)
            if computed:
                retained.append(RetainedArgument(callee, arg, computed=True))
            if computed or _SIDE_EFFECT_RE.search(arg):
                retained.extend(
                    RetainedArgument(callee, p, computed=False) for p in _read_paths(arg)
                )
            else:
                retained.append(RetainedArgument(callee, arg, computed=False))
    return tuple(retained)


@lru_cache(maxsize=4096)
def handed_names(text: str, user_functions: frozenset[str]) -> tuple[str, ...]:
    """Names handed to library calls that may run one of them as a callback: ``cmp``,
    ``&cmp``, ``(Compare)cmp``, ``desc ? down : up``. Called functions are left out."""
    names = [
        name
        for callee, args in library_calls(text, user_functions)
        if callee not in NEVER_RETAINS or callee in RUNS_A_CALLBACK
        for arg in args
        for name in _read_paths(arg)
    ]
    return tuple(dict.fromkeys(names))


def retaining_functions(
    bodies: Mapping[str, str],
    transparent: frozenset[str] = frozenset(),
    *,
    through_pointers: bool = False,
) -> frozenset[str]:
    """User functions that may hand memory to a library that keeps it, directly or
    through other user functions (named as calls or handed as callbacks).

    A call through an expression counts only once some user function retains: it may
    land there. ``through_pointers`` counts every one handing a value on: the pointer may
    hold the library function itself (``ops.put = putenv``). ``transparent`` names
    (function-like macros) are no calls.
    """
    users = frozenset(bodies)
    skipped = users | transparent
    names = {f: set(re.findall(IDENT, body)) for f, body in bodies.items()}
    retaining = {
        f
        for f, body in bodies.items()
        if any(
            (r.callee or through_pointers) and r.expression not in users
            for r in retained_by_library(body, skipped)
        )
    }
    if retaining:
        retaining |= {f for f, body in bodies.items() if calls_through_expression(body)}
    changed = True
    while changed:
        changed = False
        for function in users - retaining:
            if names[function] & retaining:
                retaining.add(function)
                changed = True
    return frozenset(retaining)


@lru_cache(maxsize=4096)
def released_through_address(text: str, user_functions: frozenset[str]) -> tuple[str, ...]:
    """Pointers ``p`` handed as ``&p`` to a call of :data:`RELEASING_THROUGH_ADDRESS`
    (``argz_add(&argz, &len, s)`` -> ``argz``, ``len``)."""
    released: list[str] = []
    for callee, args in library_calls(text, user_functions):
        if callee.startswith(RELEASING_THROUGH_ADDRESS):
            released += [arg[1:].strip() for arg in args if arg.startswith("&")]
    return tuple(released)
