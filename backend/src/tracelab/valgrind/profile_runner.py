"""Single-pass Valgrind Callgrind profile.

The program runs once under Callgrind, which counts every instruction (``Ir``) it
executes, per function and per source line, and optionally simulates a cache of a
fixed geometry (``--cache-sim``), never the host's. Collection is scoped to ``main``
(``--toggle-collect``), so dynamic-loader start-up and teardown do not drown out a
small program's own work. Callgrind dumps a whole profile when its process group gets
SIGTERM, so a timed-out run still returns the costs counted up to the cut-off.
"""

from __future__ import annotations

import logging
from pathlib import Path

from tracelab.config import Settings
from tracelab.contracts.profile import ProfileResponse
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.workspace import session_workspace
from tracelab.valgrind.callgrind import parse_callgrind
from tracelab.valgrind.process import (
    TRUNCATION_MARKER,
    clean_valgrind_log,
    read_capped,
    run_valgrind,
    valgrind_prlimit,
)
from tracelab.valgrind.profile import CACHE_GEOMETRY, parse_cache_geometry, reduce_profile

logger = logging.getLogger(__name__)

CALLGRIND_FLAGS: tuple[str, ...] = (
    "--tool=callgrind",
    "--toggle-collect=main",
    "--separate-recs=2",
    "--dump-instr=no",
    "--compress-pos=no",
    "--child-silent-after-fork=yes",
    "--vgdb=no",
)
"""``--separate-recs=2`` names deeper recursion levels ``fn'2``, which keeps
inclusive costs exact under recursion (see ``valgrind.profile``)."""
CACHE_FLAGS: tuple[str, ...] = (
    "--cache-sim=yes",
    "--I1=32768,8,64",
    "--D1=32768,8,64",
    "--LL=8388608,16,64",
)
"""The fixed simulated geometry, matching ``valgrind.profile.CACHE_GEOMETRY``."""
CALLGRIND_LOG_NOISE: tuple[str, ...] = (
    # Host cache auto-detection runs before the fixed geometry overrides it: these
    # lines describe the host CPU, not the simulation.
    "warning: L3 cache found",
    "warning: specified LL cache",
    "warning: simulated LL cache",
    # Banner.
    "Callgrind, a call-graph",
    "Copyright (C)",
    "Using Valgrind-",
    "Command:",
    "Parent PID:",
    "For interactive control",
)
EMPTY_PROFILE_MESSAGE = "No C source code was provided for the Callgrind profile."
MAX_PROFILE_BYTES = 1 << 24
"""Matches the inferior's file-size limit, which also bounds Callgrind's output file."""
DUMP_GRACE_SEC = 2.0
"""Time Callgrind gets between SIGTERM and SIGKILL to write its profile."""


def callgrind_argv(
    binary: Path, out: Path, log: Path, settings: Settings, *, simulate_cache: bool
) -> list[str]:
    return [
        *valgrind_prlimit(settings),
        "valgrind",
        *CALLGRIND_FLAGS,
        *(CACHE_FLAGS if simulate_cache else ()),
        f"--callgrind-out-file={out}",
        f"--log-file={log}",
        str(binary),
    ]


def _execute(
    binary: Path, workdir: Path, stdin: str | None, simulate_cache: bool, settings: Settings
) -> ProfileResponse:
    stdin_path = None
    if stdin:
        stdin_path = workdir / "stdin.txt"
        stdin_path.write_text(stdin, encoding="utf-8")
    out, log = workdir / "callgrind.out", workdir / "callgrind.log"
    stdout, stderr = workdir / "stdout.txt", workdir / "stderr.txt"
    run = run_valgrind(
        callgrind_argv(binary, out, log, settings, simulate_cache=simulate_cache),
        workdir,
        stdin_path,
        stdout,
        stderr,
        timeout=settings.profile_timeout_sec,
        grace=DUMP_GRACE_SEC,
    )

    raw = read_capped(out, MAX_PROFILE_BYTES).removesuffix(TRUNCATION_MARKER)
    profile = parse_callgrind(raw)
    reduction = reduce_profile(profile, SOURCE_NAME)
    cache = None
    if simulate_cache:
        cache = parse_cache_geometry(profile.descs) or CACHE_GEOMETRY.model_copy(deep=True)

    detail = None
    if run.timed_out:
        detail = (
            f"Callgrind exceeded {settings.profile_timeout_sec:g}s and was stopped; "
            "costs up to the cut-off are shown."
        )
    elif not reduction.complete:
        detail = "The Callgrind profile was cut off; only the costs read are shown."

    cap = settings.max_captured_output_bytes
    return ProfileResponse(
        status="timeout" if run.timed_out else "completed",
        detail=detail,
        exit_code=run.exit_code,
        signal=run.signal,
        stdout=read_capped(stdout, cap),
        stderr=read_capped(stderr, cap),
        log=clean_valgrind_log(read_capped(log, cap), workdir, drop_prefixes=CALLGRIND_LOG_NOISE),
        complete=reduction.complete,
        cache=cache,
        totals=reduction.totals,
        user_self=reduction.user_self,
        functions=reduction.functions,
        functions_dropped=reduction.functions_dropped,
        lines=reduction.lines,
    )


def run_callgrind(
    code: str, stdin: str | None, simulate_cache: bool, settings: Settings
) -> ProfileResponse:
    """Compile ``code`` in a private workspace and profile one run with Callgrind."""
    if not code.strip():
        return ProfileResponse(status="compile_error", compile_error=EMPTY_PROFILE_MESSAGE)
    try:
        with session_workspace(settings.workspace_root, prefix="profile-") as workdir:
            # Profile the program as written: never link the journal shim.
            compiled = compile_c(code, workdir, settings, instrument=False)
            if not compiled.ok:
                return ProfileResponse(status="compile_error", compile_error=compiled.diagnostics)
            return _execute(compiled.binary_path, workdir, stdin, simulate_cache, settings)
    except Exception as exc:
        logger.exception("callgrind profile failed")
        return ProfileResponse(status="error", detail=f"Internal Callgrind profile error: {exc}")
