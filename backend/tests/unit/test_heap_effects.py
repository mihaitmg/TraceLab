from __future__ import annotations

import pytest

from tracelab.analysis.heap_effects import calls_through_expression, count_calls


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("(*fp)(p);", True),
        ("ops[i](x);", True),
        ("s->handler(x);", True),
        ("free(p);", False),
        ("f(g(x));", False),
        ("n = (int)(a + b);", False),
        ("q = (char *)(p + 1);", False),
        ("r = (unsigned long)(x);", False),
    ],
)
def test_calls_through_expression(line: str, expected: bool) -> None:
    assert calls_through_expression(line) is expected


def test_count_calls_matches_whole_names() -> None:
    assert count_calls("free(a); free (b); my_free(c);", "free") == 2
