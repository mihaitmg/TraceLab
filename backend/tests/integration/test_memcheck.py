"""Single-pass Memcheck audits of real compiled C fixtures (gcc + valgrind)."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.valgrind.runner import EMPTY_SOURCE_MESSAGE, run_memcheck

from .conftest import _children_of, fixture_source

if shutil.which("valgrind") is None:
    pytest.skip("valgrind is required", allow_module_level=True)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]

CLEAN_PROGRAM = """\
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    int *values = malloc(8 * sizeof(int));
    for (int i = 0; i < 8; i++)
        values[i] = i * i;
    printf("%d\\n", values[7]);
    free(values);
    return 3;
}
"""


def audit(name_or_code: str, settings: Settings, stdin: str | None = None) -> AuditResponse:
    code = fixture_source(name_or_code) if name_or_code.endswith(".c") else name_or_code
    return run_memcheck(code, stdin, settings)


def test_four_leak_categories_and_invalid_write(settings: Settings) -> None:
    result = audit("memcheck_categories.c", settings)
    assert result.status == "completed"
    assert result.exit_code == 0
    assert not result.is_clean
    assert result.stdout == "done 1\n"

    leaks = result.leak_summary
    assert (leaks.definitely_lost_bytes, leaks.definitely_lost_blocks) == (16, 1)
    assert (leaks.indirectly_lost_bytes, leaks.indirectly_lost_blocks) == (16, 1)
    assert (leaks.possibly_lost_bytes, leaks.possibly_lost_blocks) == (64, 1)
    assert (leaks.still_reachable_bytes, leaks.still_reachable_blocks) == (16, 1)

    heap = result.heap_summary
    assert heap.total_allocs == 6
    assert heap.total_frees == 2
    assert heap.in_use_at_exit_bytes == leaks.total_leaked_bytes == 112
    assert heap.in_use_at_exit_blocks == 4

    kinds = {d.kind for d in result.errors}
    assert kinds == {
        "InvalidWrite",
        "Leak_DefinitelyLost",
        "Leak_IndirectlyLost",
        "Leak_PossiblyLost",
        "Leak_StillReachable",
    }
    write = next(d for d in result.errors if d.kind == "InvalidWrite")
    assert (write.file, write.function, write.line) == ("target.c", "main", 35)
    assert any("after a block of size 16" in aux for aux in (a.text for a in write.aux))
    possibly = next(d for d in result.errors if d.kind == "Leak_PossiblyLost")
    assert possibly.line == 24


def test_audit_heap_sites_for_categories(settings: Settings) -> None:
    result = audit("memcheck_categories.c", settings)
    by_line = {site.line: site for site in result.heap_sites}
    alloc = by_line[13]
    assert (alloc.function, alloc.total_blocks, alloc.total_bytes) == ("make_link", 3, 48)
    assert alloc.callees == ["malloc"]
    assert by_line[36].freed_blocks == 1
    assert sum(s.total_blocks for s in result.heap_sites) == result.heap_summary.total_allocs


def test_use_after_free_is_an_invalid_read(settings: Settings) -> None:
    result = audit("leak_and_uaf.c", settings)
    assert result.status == "completed"
    read = next(d for d in result.errors if d.kind == "InvalidRead")
    assert (read.function, read.line) == ("main", 17)
    assert read.stack[0].is_user_code
    assert any("free'd" in a.text for a in read.aux)
    leak = next(d for d in result.errors if d.kind == "Leak_DefinitelyLost")
    assert leak.line == 10
    assert result.leak_summary.definitely_lost_bytes == 16
    assert "stale=2" in result.stdout


def test_memcheck_uaf_aux_stacks_point_at_free_and_malloc_lines(settings: Settings) -> None:
    source = fixture_source("leak_and_uaf.c")
    lines = source.splitlines()

    def line_of(text: str) -> int:
        [hit] = [n for n, line in enumerate(lines, start=1) if text in line]
        return hit

    read = next(d for d in audit("leak_and_uaf.c", settings).errors if d.kind == "InvalidRead")
    freed, allocated = read.aux
    assert freed.text.endswith("free'd")
    assert [f.line for f in freed.stack if f.is_user_code] == [line_of("free(gone);")]
    assert allocated.text == "Block was alloc'd at"
    user = [f.line for f in allocated.stack if f.is_user_code]
    assert user == [line_of("struct Cell *gone = malloc")]


def test_report_log_is_readable_and_has_no_sandbox_paths(settings: Settings) -> None:
    result = audit("leak_and_uaf.c", settings)
    assert "Invalid read of size 4" in result.log
    assert "HEAP SUMMARY:" in result.log
    assert "definitely lost: 16 bytes in 1 blocks" in result.log
    assert str(settings.workspace_root) not in result.log
    assert "==" not in result.log.splitlines()[0]


def test_clean_program(settings: Settings) -> None:
    result = audit(CLEAN_PROGRAM, settings)
    assert result.status == "completed"
    assert result.is_clean
    assert result.exit_code == 3
    assert result.errors == []
    # glibc also allocates (and frees) the stdout buffer behind printf
    assert result.heap_summary.total_allocs == result.heap_summary.total_frees >= 1
    assert result.heap_summary.total_bytes_allocated >= 32
    assert result.heap_summary.in_use_at_exit_bytes == 0
    assert result.stdout == "49\n"
    assert "no leaks are possible" in result.log


def test_program_without_heap_allocations_is_clean(settings: Settings) -> None:
    """Valgrind writes ``totals: (null)`` when nothing was allocated."""
    result = audit("int main(void) { return 0; }\n", settings)
    assert (result.status, result.detail, result.is_clean) == ("completed", None, True)
    assert result.heap_summary.total_allocs == 0
    assert result.heap_sites == []


def test_math_library_calls_link_under_memcheck(settings: Settings) -> None:
    result = audit("libm_calls.c", settings)
    assert result.status == "completed"
    assert result.exit_code == 0
    assert result.stdout == "total=12.3881\n"
    assert result.is_clean
    assert result.errors == []


def test_stdin_is_forwarded(settings: Settings) -> None:
    result = audit("stdin_scanf.c", settings, stdin="5 7\n")
    assert result.status == "completed"
    assert result.stdout.strip()


def test_segfault_reports_signal_and_invalid_write(settings: Settings) -> None:
    result = audit("segfault.c", settings)
    assert result.status == "completed"
    assert result.signal == "SIGSEGV"
    assert result.exit_code is None
    assert not result.is_clean
    write = next(d for d in result.errors if d.kind == "InvalidWrite")
    assert write.line == 11


def test_timeout_stops_valgrind_and_leaves_no_processes(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", valgrind_timeout_sec=1.5)
    started = time.monotonic()
    result = audit("spin.c", settings)
    elapsed = time.monotonic() - started
    assert result.status == "timeout"
    assert result.detail is not None
    assert "1.5s" in result.detail
    assert not result.is_clean
    assert result.exit_code is None
    assert elapsed < 8
    assert not _children_of(os.getpid())


def test_compile_error(settings: Settings) -> None:
    result = audit("int main(void) { return missing; }\n", settings)
    assert result.status == "compile_error"
    assert result.compile_error is not None
    assert "missing" in result.compile_error
    assert str(settings.workspace_root) not in result.compile_error


def test_empty_source(settings: Settings) -> None:
    result = run_memcheck("  \n", None, settings)
    assert result.status == "compile_error"
    assert result.compile_error == EMPTY_SOURCE_MESSAGE


def test_workspace_is_removed(settings: Settings) -> None:
    audit("leak_and_uaf.c", settings)
    assert list(settings.workspace_root.iterdir()) == []


def test_internal_failure_is_an_error_envelope(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    result = run_memcheck(CLEAN_PROGRAM, None, Settings(workspace_root=blocker / "ws"))
    assert result.status == "error"
    assert result.detail is not None
    assert result.detail.startswith("Internal Memcheck audit error")
    assert str(tmp_path) not in result.detail
