"""Compile user C source with full debug information.

Trace binaries are *instrumented*: linked with the allocator journal shim (see
:mod:`tracelab.sandbox.alloc_shim`). Valgrind audits compile the same source plain.
"""

from __future__ import annotations

import contextlib
import os
import selectors
import subprocess
import threading
import time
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
from tracelab.sandbox.output import HeadTail, strip_workdir

SOURCE_NAME = "target.c"
BINARY_NAME = "target"
COMPILER_ADDRESS_SPACE_BYTES = 1024 * 1024 * 1024
PIPE_READ_BYTES = 64 * 1024
CANCEL_POLL_SEC = 0.05
"""How often a running compile checks for cancellation."""
CANCELLED_MESSAGE = "Compilation was cancelled."


@dataclass(frozen=True, slots=True)
class CompileResult:
    ok: bool
    source_path: Path
    binary_path: Path
    diagnostics: str
    """gcc stderr without workspace paths: its start and end, at most
    ``max_captured_output_bytes``."""
    instrumented: bool
    """Linked with the allocator journal shim."""
    cancelled: bool = False
    """Stopped because the caller's cancel event was set: nobody reads the result."""


class _CompileCancelled(Exception):
    pass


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
    cancel_event: threading.Event | None = None,
) -> CompileResult:
    """Compile ``source_code``; ``source`` is its index when the caller already built one
    (only an instrumented build reads it). Setting ``cancel_event`` stops gcc."""
    source_path = workdir / SOURCE_NAME
    binary_path = workdir / BINARY_NAME
    if cancel_event is not None and cancel_event.is_set():
        return CompileResult(False, source_path, binary_path, CANCELLED_MESSAGE, False, True)
    binary_path.unlink(missing_ok=True)
    source_path.write_text(source_code, encoding="utf-8")
    shim: Path | None = None
    unwrapped: frozenset[str] = frozenset()
    if instrument:
        index = source if source is not None else CSourceIndex(source_code)
        shim = instrumentation_object(index, settings, instrument=True)
        if shim is not None:
            unwrapped = user_defined_wrappers(index)
    if cancel_event is not None and cancel_event.is_set():  # set during a cold shim build
        return CompileResult(False, source_path, binary_path, CANCELLED_MESSAGE, False, True)

    command = gcc_command(source_path, binary_path, settings, shim=shim, unwrapped=unwrapped)
    limits = ProcessLimits(
        address_space_bytes=COMPILER_ADDRESS_SPACE_BYTES,
        cpu_sec=max(1, int(settings.compile_timeout_sec) + 1),
        max_file_bytes=settings.inferior_max_file_bytes * 4,
    )
    diagnostics = HeadTail(settings.max_captured_output_bytes)
    proc = subprocess.Popen(
        command,
        cwd=workdir,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        apply_limits(proc.pid, limits)
        _wait_draining(proc, diagnostics, settings.compile_timeout_sec, cancel_event)
    except _CompileCancelled:
        return CompileResult(False, source_path, binary_path, CANCELLED_MESSAGE, False, True)
    except subprocess.TimeoutExpired:
        return CompileResult(
            False,
            source_path,
            binary_path,
            f"Compilation exceeded {settings.compile_timeout_sec:g}s and was stopped.",
            False,
        )
    finally:
        terminate_process(proc)
        if proc.stderr is not None:
            proc.stderr.close()

    ok = proc.returncode == 0 and binary_path.exists()
    text = strip_workdir(diagnostics.text(), workdir)
    return CompileResult(ok, source_path, binary_path, text, shim is not None)


def _wait_draining(
    proc: subprocess.Popen[bytes],
    sink: HeadTail,
    timeout: float,
    cancel_event: threading.Event | None = None,
) -> None:
    """Wait for ``proc`` while feeding its stderr to ``sink``; ``TimeoutExpired`` when late,
    ``_CompileCancelled`` once ``cancel_event`` is set.

    ``communicate`` would buffer everything, and a few hundred bytes of C can make gcc
    write tens of megabytes of warnings.
    """
    if proc.stderr is None:
        raise ValueError("the process must be started with its stderr piped")
    deadline = time.monotonic() + timeout
    draining = True
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stderr, selectors.EVENT_READ)
        while (remaining := deadline - time.monotonic()) > 0:
            if cancel_event is not None:
                if cancel_event.is_set():
                    raise _CompileCancelled
                remaining = min(remaining, CANCEL_POLL_SEC)
            if not draining:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=remaining)
                    return
            elif selector.select(remaining):
                data = os.read(proc.stderr.fileno(), PIPE_READ_BYTES)
                if data:
                    sink.feed(data)
                else:
                    draining = False  # gcc closed its stderr: wait for it to exit
    proc.wait(timeout=0)  # ``TimeoutExpired`` while it still runs past the deadline
