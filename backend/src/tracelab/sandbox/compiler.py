"""Compile user C source with full debug information.

Trace binaries are *instrumented*: linked with the allocator journal shim (see
:mod:`tracelab.sandbox.alloc_shim`). Valgrind audits compile the same source plain.
"""

from __future__ import annotations

import subprocess
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings
from tracelab.sandbox.alloc_shim import (
    defines_wrapped_symbol,
    shim_link_flags,
    shim_object,
    user_defined_wrappers,
)
from tracelab.sandbox.limits import ProcessLimits, apply_limits, terminate_process

SOURCE_NAME = "target.c"
BINARY_NAME = "target"
COMPILER_ADDRESS_SPACE_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class CompileResult:
    ok: bool
    source_path: Path
    binary_path: Path
    diagnostics: str
    """gcc stderr with the workspace directory stripped from file paths."""
    instrumented: bool
    """Linked with the allocator journal shim."""


def gcc_command(
    source_path: Path,
    binary_path: Path,
    settings: Settings,
    *,
    shim: Path | None = None,
    unwrapped: Collection[str] = (),
) -> list[str]:
    instrumentation = [str(shim), *shim_link_flags(unwrapped)] if shim is not None else []
    return [
        "gcc",
        *settings.gcc_flags,
        "-o",
        str(binary_path),
        str(source_path),
        *instrumentation,
        *settings.gcc_link_flags,
    ]


def instrumentation_object(
    source: CSourceIndex, settings: Settings, *, instrument: bool
) -> Path | None:
    """The shim object to link, or ``None`` to compile the program plain."""
    if not instrument:
        return None
    if defines_wrapped_symbol(source) is not None:
        return None
    return shim_object(settings)


def compile_c(
    source_code: str,
    workdir: Path,
    settings: Settings,
    *,
    instrument: bool = False,
    source: CSourceIndex | None = None,
) -> CompileResult:
    """Compile ``source_code``; ``source`` is its index when the caller already built one
    (only an instrumented build reads it)."""
    source_path = workdir / SOURCE_NAME
    binary_path = workdir / BINARY_NAME
    binary_path.unlink(missing_ok=True)
    source_path.write_text(source_code, encoding="utf-8")
    shim: Path | None = None
    unwrapped: frozenset[str] = frozenset()
    if instrument:
        index = source if source is not None else CSourceIndex(source_code)
        shim = instrumentation_object(index, settings, instrument=True)
        if shim is not None:
            unwrapped = user_defined_wrappers(index)

    proc = subprocess.Popen(
        gcc_command(
            source_path,
            binary_path,
            settings,
            shim=shim,
            unwrapped=unwrapped,
        ),
        cwd=workdir,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    apply_limits(
        proc.pid,
        ProcessLimits(
            address_space_bytes=COMPILER_ADDRESS_SPACE_BYTES,
            cpu_sec=max(1, int(settings.compile_timeout_sec) + 1),
            max_file_bytes=settings.inferior_max_file_bytes * 4,
        ),
    )
    try:
        _, stderr = proc.communicate(timeout=settings.compile_timeout_sec)
    except subprocess.TimeoutExpired:
        terminate_process(proc)
        return CompileResult(
            False,
            source_path,
            binary_path,
            f"Compilation exceeded {settings.compile_timeout_sec:g}s and was stopped.",
            False,
        )
    finally:
        terminate_process(proc)

    diagnostics = stderr.replace(f"{workdir}/", "")
    ok = proc.returncode == 0 and binary_path.exists()
    return CompileResult(ok, source_path, binary_path, diagnostics, shim is not None)
