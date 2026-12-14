from __future__ import annotations

import pytest

from tracelab.analysis.memory_writes import writes_through_pointer


@pytest.mark.parametrize(
    "statement",
    [
        "((void **)buf)[0] = blk;",
        "*(void **)buf = blk;",
        "*(p + 1) = blk;",
        "**pp = blk;",
        "(*pp)->next = blk;",
        "((struct N *)p)->next = blk;",
        "get()->next = blk;",
        "buf[0]\n= blk;",
        "= blk;",  # the lvalue is out of sight
        "*(int *)p += 1;",
        "a[i] <<= 2;",
        "p->flags |= 4;",
        "(*p)++;",
        "++*p;",
        "++(*p);",
        "--p->count;",
        "a[i].n++;",
        "p->n--;",
        "return ++*p;",
        "int x = (*p = 3);",
        "x = y = p->n = 3;",
        "void *old = tab[1] = b;",  # only the first ``=`` of a declarator initializes
        "int n = 1, *q = *pp = b;",
        "int n = k = p->n = 3;",
        "int n = c ? *p = 1 : 2;",
        "x = (p[0] = b) != 0;",
        "if ((p->next = b)) x = 1;",
        "if (x) **pp = b;",
        "for (i = 0; i < 3; i++) *(p + i) = 0;",
        "while (*d++ = *s++);",
        "case 1: *p = 3;",
        "else *p = 3;",
        "*p++ = b;",
    ],
)
def test_writes_through_a_pointer(statement: str) -> None:
    assert writes_through_pointer(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "x = 1;",
        "s.x = **p;",
        "x = y = *p;",
        "x += a[i] * *p;",
        "int *q = p, *r = a[i], n = 2;",
        "int arr[3] = {1, *p, 3};",
        "int a = b = *p, c[2] = {0};",
        "int same = *p == *q, *r = p;",
        "struct P v = { .x = *p, .y = 2 };",
        "v = (struct P){ .x = p->n };",
        "int t[3] = { [1] = 5 };",
        "i++;",
        "x = a[i++] + *p++;",
        "return ++i;",
        "x = a - --b;",
        "for (int i = 0, *q = p; i <= n && q[i] != 2; ++i) total += q[i];",
        "if (a == b || *p >= 2) x = 1; else y = 2;",
        "n = sizeof(p->x = 3);",  # never evaluated
        "p = p->next;",
        "",
    ],
)
def test_plain_variables_and_declarations_are_no_memory_writes(statement: str) -> None:
    assert not writes_through_pointer(statement)
