import gc
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings
from tracelab.sandbox import alloc_shim, compiler
from tracelab.sandbox.alloc_shim import (
    WRAPPED_SYMBOLS,
    defines_wrapped_symbol,
    shim_link_flags,
    shim_object,
    user_defined_wrappers,
)
from tracelab.sandbox.compiler import (
    CompileResult,
    compile_c,
    gcc_command,
    instrumentation_object,
)
from tracelab.sandbox.output import TRUNCATION_MARKER
from tracelab.valgrind import profile_runner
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


def test_source_defining_an_ownership_call_only_drops_that_wrap(tmp_path: Path) -> None:
    shim = tmp_path / "shim.o"
    shim.write_bytes(b"")
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=shim)
    code = (
        "#include <stdlib.h>\n#include <string.h>\n"
        "char *strdup(const char *s) { char *d = malloc(strlen(s) + 1); return strcpy(d, s); }\n"
        'int main(void) { free(strdup("x")); return 0; }\n'
    )
    index = CSourceIndex(code)
    assert defines_wrapped_symbol(index) is None
    assert user_defined_wrappers(index) == frozenset({"strdup"})
    assert instrumentation_object(index, settings, instrument=True) == shim
    argv = gcc_command(tmp_path / "t.c", tmp_path / "t", settings, shim=shim, unwrapped={"strdup"})
    wrap = next(arg for arg in argv if arg.startswith("-Wl,--wrap="))
    assert "--wrap=strdup" not in wrap.split(",")
    assert "--wrap=malloc" in wrap.split(",")


def test_a_user_vasprintf_also_drops_the_asprintf_wrap() -> None:
    """The ``asprintf`` wrapper formats through ``vasprintf``; without that wrap it would
    call a symbol that does not exist."""
    index = CSourceIndex(
        "#include <stdarg.h>\n"
        "int vasprintf(char **out, const char *fmt, va_list args) { return -1; }\n"
        "int main(void) { return 0; }\n"
    )
    assert user_defined_wrappers(index) == frozenset({"vasprintf", "asprintf"})


def test_a_user_asprintf_keeps_the_vasprintf_wrap() -> None:
    index = CSourceIndex("int asprintf(char **o, const char *f, ...) { return -1; }\n")
    assert user_defined_wrappers(index) == frozenset({"asprintf"})


@pytest.mark.parametrize("name", ["__wrap_strdup", "__wrap_getline", "__wrap_malloc"])
def test_a_program_defining_a_wrapper_itself_is_compiled_plain(tmp_path: Path, name: str) -> None:
    """Both definitions in one binary would be a duplicate symbol."""
    shim = tmp_path / "shim.o"
    shim.write_bytes(b"")
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=shim)
    index = CSourceIndex(f"void *{name}(void *p) {{ return p; }}\nint main(void) {{ return 0; }}\n")
    assert defines_wrapped_symbol(index) == name.removeprefix("__wrap_")
    assert instrumentation_object(index, settings, instrument=True) is None


def test_lazy_shim_is_rebuilt_when_the_cached_object_disappears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds: list[Path] = []

    def fake_build(dest: Path) -> None:
        builds.append(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"obj")

    monkeypatch.setattr(alloc_shim, "build_shim_object", fake_build)
    # Explicit None: the image sets TRACELAB_ALLOC_SHIM_OBJECT, which would skip the lazy path.
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=None)
    first = shim_object(settings)
    assert first is not None
    assert shim_object(settings) == first
    assert len(builds) == 1
    first.unlink()
    assert shim_object(settings) == first
    assert len(builds) == 2


def test_lazy_shim_cache_is_keyed_by_flags_and_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An object built for other flags or another architecture is never reused."""

    def fake_build(dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"obj")

    monkeypatch.setattr(alloc_shim, "build_shim_object", fake_build)
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=None)
    base = shim_object(settings)
    monkeypatch.setattr(alloc_shim, "SHIM_CFLAGS", (*alloc_shim.SHIM_CFLAGS, "-fno-inline"))
    flagged = shim_object(settings)
    monkeypatch.setattr("platform.machine", lambda: "riscv64")
    moved = shim_object(settings)
    assert len({base, flagged, moved}) == 3


def test_lazy_shim_failure_falls_back_to_plain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing_source() -> dict[str, bytes]:
        raise FileNotFoundError("alloc_journal.c")

    monkeypatch.setattr(alloc_shim, "shim_sources", missing_source)
    assert shim_object(Settings(workspace_root=tmp_path, alloc_shim_object=None)) is None


def test_lazy_shim_is_retried_after_a_failed_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[Path] = []

    def flaky_build(dest: Path) -> None:
        attempts.append(dest)
        if len(attempts) == 1:
            raise OSError("no space left on device")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"obj")

    monkeypatch.setattr(alloc_shim, "build_shim_object", flaky_build)
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=None)
    assert shim_object(settings) is None
    built = shim_object(settings)
    assert built is not None
    assert shim_object(settings) == built
    assert len(attempts) == 2


def test_source_defining_free_is_compiled_plain(tmp_path: Path) -> None:
    shim = tmp_path / "shim.o"
    shim.write_bytes(b"")
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=shim)
    defining = "void free(void *p) { (void)p; }\nint main(void) { return 0; }\n"
    plain = "#include <stdlib.h>\nint main(void) { free(malloc(4)); return 0; }\n"

    assert defines_wrapped_symbol(CSourceIndex(defining)) == "free"
    assert defines_wrapped_symbol(CSourceIndex(plain)) is None
    assert instrumentation_object(CSourceIndex(defining), settings, instrument=True) is None
    assert instrumentation_object(CSourceIndex(plain), settings, instrument=True) == shim
    assert instrumentation_object(CSourceIndex(plain), settings, instrument=False) is None


def test_missing_configured_shim_falls_back_to_plain(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=tmp_path / "absent.o")
    assert shim_object(settings) is None


def test_valgrind_compile_is_never_instrumented(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []

    def fake_compile(
        code: str,
        workdir: Path,
        settings: Settings,
        *,
        instrument: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> CompileResult:
        seen.append(instrument)
        return CompileResult(False, workdir / "target.c", workdir / "target", "stop", False)

    monkeypatch.setattr(valgrind_runner, "compile_c", fake_compile)
    response = valgrind_runner.run_memcheck(
        "int main(void) { return 0; }\n", None, Settings(workspace_root=tmp_path)
    )
    assert response.status == "compile_error"
    assert seen == [False]


class _CountingIndex(CSourceIndex):
    built = 0

    def __init__(self, text: str) -> None:
        type(self).built += 1
        super().__init__(text)


@pytest.mark.parametrize(
    ("instrument", "given", "expected"), [(True, False, 1), (True, True, 0), (False, False, 0)]
)
def test_compiling_parses_the_source_at_most_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    instrument: bool,
    given: bool,
    expected: int,
) -> None:
    shim = tmp_path / "shim.o"
    shim.write_bytes(b"")
    settings = Settings(workspace_root=tmp_path, alloc_shim_object=shim)
    code = "#include <stdlib.h>\nint main(void) { free(malloc(4)); return 0; }\n"
    index = CSourceIndex(code) if given else None
    monkeypatch.setattr(compiler, "CSourceIndex", _CountingIndex)
    _CountingIndex.built = 0
    compile_c(code, tmp_path, settings, instrument=instrument, source=index)
    assert _CountingIndex.built == expected


WARNING_BOMB = """#define W _Pragma("GCC warning \\"a long warning repeated over and over\\"")
#define A W W W W W W W W W W
#define B A A A A A A A A A A
#define C B B B B B B B B B B
int main(void) { C C return 0; }
"""
"""A few hundred bytes of valid C that gcc answers with megabytes of warnings."""


def _fake_gcc(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    """Run ``script`` (``$1`` is the source path) in place of gcc."""

    def command(source: Path, binary: Path, *_: object, **__: object) -> list[str]:
        return ["sh", "-c", script, "sh", str(source), str(binary)]

    monkeypatch.setattr(compiler, "gcc_command", command)


def test_endless_warnings_are_capped_without_failing_the_compile(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, max_captured_output_bytes=10_000)
    result = compile_c(WARNING_BOMB, tmp_path, settings)
    assert result.ok
    assert "a long warning" in result.diagnostics
    assert result.diagnostics.count(TRUNCATION_MARKER) == 1
    assert len(result.diagnostics.encode()) <= 10_000 + len(TRUNCATION_MARKER) + 1


def test_warnings_past_the_file_size_limit_do_not_fail_the_compile(tmp_path: Path) -> None:
    settings = Settings(compile_timeout_sec=30)
    bomb = WARNING_BOMB.replace("int main", "#define D C C C C C C C C C C\nint main")
    bomb = bomb.replace("{ C C", "{ D D D D D D D D D D")  # 100,000 warnings, 77 MB
    result = compile_c(bomb, tmp_path, settings)
    assert result.ok
    assert TRUNCATION_MARKER in result.diagnostics


@pytest.mark.parametrize(
    ("ending", "error"),
    [
        ("int main(void) { return missing; }\n", "undeclared (first use in this function)"),
        (
            "int absent(void);\nint main(void) { return absent(); }\n",
            "undefined reference to `absent'",
        ),
    ],
    ids=["compiler", "linker"],
)
def test_the_error_behind_a_flood_of_warnings_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: str, error: str
) -> None:
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    unused = "".join(f"    int unused_{i};\n" for i in range(2000))
    result = compile_c(f"void f(void) {{\n{unused}}}\n{ending}", tmp_path, Settings())
    assert not result.ok
    head, _, tail = result.diagnostics.partition(TRUNCATION_MARKER)
    assert "unused variable" in head
    assert error not in head
    assert error in tail


def test_short_diagnostics_are_whole(tmp_path: Path) -> None:
    result = compile_c("int main(void) { return missing; }\n", tmp_path, Settings())
    assert not result.ok
    assert result.diagnostics.startswith("target.c:")
    assert "missing" in result.diagnostics
    assert TRUNCATION_MARKER not in result.diagnostics


def test_diagnostics_leave_no_file_the_program_could_read(tmp_path: Path) -> None:
    compile_c("int main(void) { return 0; }\n", tmp_path, Settings())
    assert sorted(os.listdir(tmp_path)) == ["target", "target.c"]


def test_the_bare_workspace_path_is_stripped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_gcc(monkeypatch, 'echo "$1:1: bad" >&2; echo "cannot read ${1%/*}: no" >&2; exit 1')
    result = compile_c("", tmp_path, Settings())
    assert result.diagnostics == "target.c:1: bad\ncannot read .: no\n"


def test_a_workspace_path_cut_by_the_cap_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_gcc(monkeypatch, 'echo first >&2; for i in 1 2 3; do echo "$1" >&2; done; echo last >&2')
    half = len(f"first\n{tmp_path}/target.c\n") - len("target.c\n") - 2  # inside a path
    result = compile_c("", tmp_path, Settings(max_captured_output_bytes=2 * half))
    assert result.diagnostics == f"first{TRUNCATION_MARKER}\nlast\n"


def test_a_compiler_that_closes_its_output_still_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_gcc(monkeypatch, "exec 2>&-; sleep 30")
    result = compile_c("", tmp_path, Settings(compile_timeout_sec=0.2))
    assert "exceeded 0.2s" in result.diagnostics


def test_a_compiler_that_never_stops_writing_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_gcc(monkeypatch, "yes warning >&2")
    result = compile_c("", tmp_path, Settings(compile_timeout_sec=0.2))
    assert "exceeded 0.2s" in result.diagnostics


def test_a_child_whose_limits_cannot_be_set_is_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[subprocess.Popen[Any]] = []

    class RecordingPopen(subprocess.Popen[Any]):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            started.append(self)

    def refuse(*_: object) -> None:
        raise PermissionError("prlimit refused")

    _fake_gcc(monkeypatch, "sleep 30")
    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    monkeypatch.setattr(compiler, "apply_limits", refuse)
    with pytest.raises(PermissionError, match="prlimit refused"):
        compile_c("", tmp_path, Settings())
    assert [proc.returncode is not None for proc in started] == [True]


@pytest.mark.filterwarnings("error")
def test_a_timeout_closes_every_descriptor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    unraisable: list[object] = []
    monkeypatch.setattr("sys.unraisablehook", lambda info: unraisable.append(info.exc_value))
    _fake_gcc(monkeypatch, "sleep 30")
    result = compile_c("", tmp_path, Settings(compile_timeout_sec=0.05))
    gc.collect()
    assert not result.ok
    assert "exceeded 0.05s" in result.diagnostics
    assert unraisable == []  # no ``ResourceWarning: unclosed file``


def test_undecodable_diagnostics_are_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_gcc(monkeypatch, "printf 'bad \\377 byte' >&2; exit 1")
    assert compile_c("", tmp_path, Settings()).diagnostics == "bad \ufffd byte"


def _reaped(started: list[subprocess.Popen[Any]]) -> bool:
    return [proc.returncode is not None for proc in started] == [True]


def _recording_popen(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen[Any]]:
    started: list[subprocess.Popen[Any]] = []

    class RecordingPopen(subprocess.Popen[Any]):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            started.append(self)

    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    return started


@pytest.mark.parametrize("script", ["sleep 30", "exec 2>&-; sleep 30", "yes warning >&2"])
def test_a_cancelled_compile_stops_and_reaps_the_compiler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str
) -> None:
    _fake_gcc(monkeypatch, script)
    started = _recording_popen(monkeypatch)
    cancel = threading.Event()
    timer = threading.Timer(0.1, cancel.set)
    timer.start()
    began = time.monotonic()
    try:
        result = compile_c("", tmp_path, Settings(compile_timeout_sec=30), cancel_event=cancel)
    finally:
        timer.cancel()
    assert time.monotonic() - began < 5  # well before the 30 s compile limit
    assert result.cancelled
    assert not result.ok
    assert _reaped(started)


def test_a_compile_cancelled_before_it_starts_runs_no_compiler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_gcc(monkeypatch, "sleep 30")
    started = _recording_popen(monkeypatch)
    cancel = threading.Event()
    cancel.set()
    result = compile_c("", tmp_path, Settings(compile_timeout_sec=30), cancel_event=cancel)
    assert result.cancelled
    assert not result.ok
    assert started == []


def test_a_cancel_during_the_shim_build_runs_no_compiler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cold dev shim build can take a while: a cancel landing meanwhile spawns no gcc."""
    cancel = threading.Event()
    shim = tmp_path / "shim.o"
    shim.write_bytes(b"")

    def slow_shim(*_: object, **__: object) -> Path:
        cancel.set()
        return shim

    _fake_gcc(monkeypatch, "sleep 30")
    monkeypatch.setattr(compiler, "instrumentation_object", slow_shim)
    started = _recording_popen(monkeypatch)
    result = compile_c(
        "int main(void) { return 0; }\n",
        tmp_path,
        Settings(workspace_root=tmp_path, compile_timeout_sec=30),
        instrument=True,
        cancel_event=cancel,
    )
    assert result.cancelled
    assert started == []


def test_an_unset_cancel_event_lets_the_compile_finish(tmp_path: Path) -> None:
    result = compile_c(
        "int main(void) { return 0; }\n", tmp_path, Settings(), cancel_event=threading.Event()
    )
    assert result.ok
    assert not result.cancelled


@pytest.mark.parametrize(
    ("module", "call"),
    [
        (valgrind_runner, lambda c, s, e: valgrind_runner.run_memcheck(c, None, s, cancel_event=e)),
        (
            profile_runner,
            lambda c, s, e: profile_runner.run_callgrind(c, None, False, s, cancel_event=e),
        ),
    ],
    ids=["memcheck", "callgrind"],
)
def test_valgrind_runs_hand_their_cancel_event_to_the_compiler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module: Any, call: Any
) -> None:
    seen: list[threading.Event | None] = []

    def fake_compile(code: str, workdir: Path, settings: Settings, **kwargs: Any) -> CompileResult:
        seen.append(kwargs.get("cancel_event"))
        return CompileResult(
            False, workdir / "target.c", workdir / "target", "", False, cancelled=True
        )

    monkeypatch.setattr(module, "compile_c", fake_compile)
    cancel = threading.Event()
    response = call("int main(void) { return 0; }\n", Settings(workspace_root=tmp_path), cancel)
    assert seen == [cancel]
    assert response.status == "error"
    assert response.detail == module.CANCELLED
