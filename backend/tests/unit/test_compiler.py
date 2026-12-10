from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings
from tracelab.sandbox.alloc_shim import (
    WRAPPED_SYMBOLS,
    defines_wrapped_symbol,
    shim_link_flags,
    shim_object,
)
from tracelab.sandbox.compiler import CompileResult, gcc_command, instrumentation_object
from tracelab.valgrind import runner as valgrind_runner


def test_link_flags_follow_the_source_file(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)
    source = tmp_path / "target.c"
    binary = tmp_path / "target"

    argv = gcc_command(source, binary, settings)

    assert argv[0] == "gcc"
    assert argv[argv.index("-o") + 1] == str(binary)
    source_at = argv.index(str(source))
    # The linker resolves libraries left to right, so they must come after the object.
    assert argv[source_at + 1 :] == list(settings.gcc_link_flags)
    assert all(argv.index(flag) < source_at for flag in settings.gcc_flags)


def test_math_library_is_linked_by_default(tmp_path: Path) -> None:
    argv = gcc_command(tmp_path / "target.c", tmp_path / "target", Settings())
    assert argv[-1] == "-lm"


def test_instrumented_command_links_shim_and_wraps_every_symbol(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)
    source = tmp_path / "target.c"
    shim = tmp_path / "alloc_journal.o"

    argv = gcc_command(source, tmp_path / "target", settings, shim=shim)

    source_at = argv.index(str(source))
    assert argv[source_at + 1] == str(shim)
    wrap = argv[source_at + 2]
    assert wrap.startswith("-Wl,")
    wrapped = [part.removeprefix("--wrap=") for part in wrap.removeprefix("-Wl,").split(",")]
    assert wrapped == list(WRAPPED_SYMBOLS)
    assert argv[source_at + 3 :] == list(settings.gcc_link_flags)
    assert shim_link_flags() == [wrap]


def test_wrapped_symbols_cover_the_allocator_and_ownership_calls() -> None:
    assert set(WRAPPED_SYMBOLS) == {
        "malloc",
        "calloc",
        "realloc",
        "reallocarray",
        "free",
        "aligned_alloc",
        "posix_memalign",
        "strdup",
        "strndup",
        "getline",
        "getdelim",
        "asprintf",
        "vasprintf",
        "realpath",
    }


def test_source_defining_free_is_compiled_plain(tmp_path: Path) -> None:
    shim = tmp_path / "shim.o"
    shim.write_bytes(b"")
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=shim)
    defining = "void free(void *p) { (void)p; }\nint main(void) { return 0; }\n"
    plain = "#include <stdlib.h>\nint main(void) { free(malloc(4)); return 0; }\n"

    assert defines_wrapped_symbol(CSourceIndex(defining)) == "free"
    assert defines_wrapped_symbol(CSourceIndex(plain)) is None
    assert instrumentation_object(defining, settings, instrument=True) is None
    assert instrumentation_object(plain, settings, instrument=True) == shim
    assert instrumentation_object(plain, settings, instrument=False) is None


def test_missing_configured_shim_falls_back_to_plain(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=tmp_path / "absent.o")
    assert shim_object(settings) is None


def test_valgrind_compile_is_never_instrumented(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []

    def fake_compile(
        code: str, workdir: Path, settings: Settings, *, instrument: bool = False
    ) -> CompileResult:
        seen.append(instrument)
        return CompileResult(False, workdir / "target.c", workdir / "target", "stop", False)

    monkeypatch.setattr(valgrind_runner, "compile_c", fake_compile)
    response = valgrind_runner.run_memcheck(
        "int main(void) { return 0; }\n", None, Settings(workspace_root=tmp_path)
    )
    assert response.status == "compile_error"
    assert seen == [False]
