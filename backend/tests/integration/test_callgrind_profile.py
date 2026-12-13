"""Callgrind profiles of real compiled C fixtures (gcc + valgrind)."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.profile import FunctionCost, LineCost, ProfileCosts, ProfileResponse
from tracelab.valgrind.profile import CACHE_GEOMETRY
from tracelab.valgrind.profile_runner import (
    ARM64_OUT_OF_MEMORY_HINT,
    EMPTY_PROFILE_MESSAGE,
    KILLED_BEFORE_DUMP,
    OUT_OF_MEMORY,
    call_graph_reliable,
    run_callgrind,
)

from .conftest import _children_of, fixture_source

if shutil.which("valgrind") is None:
    pytest.skip("valgrind is required", allow_module_level=True)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]

RELIABLE = call_graph_reliable()
"""``False`` on arm64, where Callgrind counts plain branches as calls (KDE bug 529455)."""


def profile(
    name_or_code: str,
    settings: Settings,
    *,
    cache: bool = False,
    stdin: str | None = None,
    bind_now: bool = True,
) -> ProfileResponse:
    code = fixture_source(name_or_code) if name_or_code.endswith(".c") else name_or_code
    return run_callgrind(code, stdin, cache, settings, bind_now)


def fn(result: ProfileResponse, name: str) -> FunctionCost:
    return next(f for f in result.functions if f.name == name)


def within(costs: ProfileCosts, bound: ProfileCosts) -> bool:
    return all(v <= getattr(bound, k) for k, v in costs.model_dump().items())


def test_ir_only_profile(settings: Settings) -> None:
    result = profile("profile_recursion.c", settings)
    assert result.status == "completed"
    assert result.complete
    assert result.exit_code == 0
    assert result.stdout == "6765 0 500500\n"
    assert result.cache is None
    assert result.totals.ir > 0
    assert result.totals.d1mr == 0
    assert result.call_graph_reliable is RELIABLE
    main, fib = fn(result, "main"), fn(result, "fib")
    assert fib.inclusive_cost.ir <= result.totals.ir
    even, odd = fn(result, "is_even"), fn(result, "is_odd")
    assert fib.self_cost.ir > even.self_cost.ir > 0
    if RELIABLE:
        assert fib.calls == 21891
        assert (even.calls, odd.calls) == (251, 251)
        assert odd.inclusive_cost.ir < even.inclusive_cost.ir <= result.totals.ir
        assert main.inclusive_cost.ir == result.totals.ir
    assert all(line.file == "target.c" for line in result.lines)
    assert sum(line.self_cost.ir for line in result.lines) == result.user_self.ir
    rows: list[FunctionCost | LineCost] = [*result.functions, *result.lines]
    for row in rows:
        assert within(row.inclusive_cost, result.totals), row


LAZY_BINDING_FRAMES = ("_dl_fixup", "_dl_runtime_resolve")


def lazy_binding_rows(result: ProfileResponse) -> list[str]:
    return [f.name for f in result.functions if f.name.startswith(LAZY_BINDING_FRAMES)]


def test_bind_now_keeps_lazy_binding_out_of_the_profile(settings: Settings) -> None:
    eager = profile("profile_lazy_binding.c", settings)
    lazy = profile("profile_lazy_binding.c", settings, bind_now=False)
    for result in (eager, lazy):
        assert result.status == "completed"
        assert result.stdout == "225\n"
    assert eager.bind_now is True
    assert lazy.bind_now is False
    assert lazy_binding_rows(eager) == []
    assert any(name.startswith("_dl_fixup") for name in lazy_binding_rows(lazy))
    assert any(name.startswith("_dl_runtime_resolve") for name in lazy_binding_rows(lazy))
    assert eager.totals.ir < lazy.totals.ir


def test_ir_is_deterministic(settings: Settings) -> None:
    first = profile("profile_recursion.c", settings)
    second = profile("profile_recursion.c", settings)
    assert first.totals.ir == second.totals.ir
    assert [(ln.line, ln.self_cost.ir) for ln in first.lines] == [
        (ln.line, ln.self_cost.ir) for ln in second.lines
    ]


def test_cache_friendly_vs_unfriendly(settings: Settings) -> None:
    simulated = profile("profile_cache_traversal.c", settings, cache=True)
    assert simulated.status == "completed"
    assert simulated.cache == CACHE_GEOMETRY
    rows, cols = fn(simulated, "by_rows").self_cost, fn(simulated, "by_cols").self_cost
    assert cols.d1mr > 10 * rows.d1mr
    assert cols.dlmr > 10 * rows.dlmr
    assert "L3 cache found" not in simulated.log
    assert "LL cache" not in simulated.log
    plain = profile("profile_cache_traversal.c", settings)
    assert plain.cache is None
    assert plain.totals.ir == simulated.totals.ir


def test_timeout_returns_partial_profile(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", profile_timeout_sec=1.5)
    started = time.monotonic()
    result = profile("profile_spin.c", settings)
    elapsed = time.monotonic() - started
    assert result.status == "timeout"
    assert result.detail is not None
    assert "1.5s" in result.detail
    assert result.exit_code is None
    assert result.totals.ir > 0
    spin = fn(result, "spin")
    assert spin.is_user
    assert spin.self_cost.ir > 0
    assert fn(result, "main").inclusive_cost.ir <= result.totals.ir
    assert elapsed < 5
    assert not _children_of(os.getpid())


def test_endless_unconditional_loop(tmp_path: Path) -> None:
    """``for (;;)`` runs into the timeout where calls are decoded exactly; on arm64 every
    pass is a call to Callgrind, which runs out of memory first and says why."""
    settings = Settings(workspace_root=tmp_path / "ws", profile_timeout_sec=1.5)
    code = "volatile unsigned long n;\nint main(void) {\n    for (;;)\n        n++;\n}\n"
    result = profile(code, settings)
    assert result.call_graph_reliable is RELIABLE
    if RELIABLE:
        assert result.status == "timeout"
        assert result.totals.ir > 0
    else:
        assert result.status == "error"
        assert result.detail == OUT_OF_MEMORY + ARM64_OUT_OF_MEMORY_HINT
        assert result.totals.ir == 0
        assert result.exit_code is None
    assert str(tmp_path) not in result.stderr + result.log
    assert "aspacem" not in result.stderr
    assert not _children_of(os.getpid())


def test_timeout_without_a_dump_says_so(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", profile_timeout_sec=1.0)
    result = profile("profile_ignore_sigterm.c", settings)
    assert result.status == "timeout"
    assert result.detail is not None
    assert KILLED_BEFORE_DUMP in result.detail
    assert "costs up to the cut-off" not in result.detail
    assert result.totals.ir == 0
    assert result.complete is False
    assert not _children_of(os.getpid())


def test_crash_still_returns_the_profile(settings: Settings) -> None:
    code = (
        "static int work(int *p, int n) {\n"
        "    int s = 0;\n"
        "    for (int i = 0; i < n; i++) s += i;\n"
        "    return s + *p;\n"
        "}\n"
        "int main(void) { return work((int *)0, 1000); }\n"
    )
    result = profile(code, settings)
    assert result.status == "completed"
    assert result.signal == "SIGSEGV"
    assert result.exit_code is None
    assert result.complete
    assert fn(result, "work").self_cost.ir > 0


def test_response_never_mentions_the_workspace(settings: Settings) -> None:
    for cache in (False, True):
        result = profile("profile_recursion.c", settings, cache=cache)
        dumped = result.model_dump_json()
        assert str(settings.workspace_root) not in dumped
        assert tempfile.gettempdir() not in dumped
        assert "L3 cache found" not in result.log


def test_compile_error_and_empty_source(settings: Settings) -> None:
    result = profile("int main(void) { return missing; }\n", settings)
    assert result.status == "compile_error"
    assert result.compile_error is not None
    assert "missing" in result.compile_error
    assert str(settings.workspace_root) not in result.compile_error
    empty = run_callgrind("  \n", None, False, settings)
    assert empty.status == "compile_error"
    assert empty.compile_error == EMPTY_PROFILE_MESSAGE


def test_stdin_reaches_the_program(settings: Settings) -> None:
    code = (
        "#include <stdio.h>\n"
        "int main(void) {\n"
        "    int a = 0, b = 0;\n"
        '    if (scanf("%d %d", &a, &b) != 2) return 1;\n'
        '    printf("%d\\n", a + b);\n'
        "    return 0;\n"
        "}\n"
    )
    result = profile(code, settings, stdin="40 2\n")
    assert result.status == "completed"
    assert result.stdout == "42\n"


def test_workspace_is_removed(settings: Settings) -> None:
    profile("profile_recursion.c", settings)
    assert list(settings.workspace_root.iterdir()) == []


def test_internal_failure_is_an_error_envelope(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    result = run_callgrind(
        "int main(void){return 0;}\n", None, False, Settings(workspace_root=blocker / "ws")
    )
    assert result.status == "error"
    assert result.detail is not None
    assert result.detail.startswith("Internal Callgrind profile error")
    assert str(tmp_path) not in result.detail
