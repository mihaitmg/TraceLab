"""Compile user C source with full debug information."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from tracelab.config import Settings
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


def gcc_command(source_path: Path, binary_path: Path, settings: Settings) -> list[str]:
    return [
        "gcc",
        *settings.gcc_flags,
        "-o",
        str(binary_path),
        str(source_path),
        *settings.gcc_link_flags,
    ]


def compile_c(source_code: str, workdir: Path, settings: Settings) -> CompileResult:
    source_path = workdir / SOURCE_NAME
    binary_path = workdir / BINARY_NAME
    binary_path.unlink(missing_ok=True)
    source_path.write_text(source_code, encoding="utf-8")

    proc = subprocess.Popen(
        gcc_command(source_path, binary_path, settings),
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
        )
    finally:
        terminate_process(proc)

    diagnostics = stderr.replace(f"{workdir}/", "")
    ok = proc.returncode == 0 and binary_path.exists()
    return CompileResult(ok, source_path, binary_path, diagnostics)
