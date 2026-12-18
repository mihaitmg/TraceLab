"""Single-pass Valgrind Callgrind profile.

The program runs once under Callgrind, which counts every instruction (``Ir``) it
executes, per function and per source line, and optionally simulates a cache of a
fixed geometry (``--cache-sim``), never the host's. Collection is scoped to ``main``
(``--toggle-collect``), so dynamic-loader start-up and teardown do not drown out a
small program's own work. Callgrind dumps a whole profile when its process group gets
SIGTERM, so a timed-out run still returns the costs counted up to the cut-off.

By default the program runs with ``LD_BIND_NOW=1``: the dynamic loader resolves every
library symbol before ``main``, so the first call to ``malloc`` or ``printf`` does not
bring lazy-binding work (``_dl_runtime_resolve``, ``_dl_fixup``, symbol lookup) into the
collected costs. Turning it off keeps lazy binding, to study PLT/GOT resolution.

On arm64, Valgrind decodes a plain ``B`` branch as a call (KDE bug 529455, unfixed in
releases up to at least 3.28): call counts and the call graph drift, so profiles there
mark the call graph unreliable and only self costs and totals are shown as exact.
"""

from __future__ import annotations

import logging
import os
import platform
import threading
from pathlib import Path

from tracelab.config import Settings
from tracelab.contracts.profile import ProfileResponse
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.output import read_capped
from tracelab.sandbox.workspace import session_workspace
from tracelab.valgrind.callgrind import parse_callgrind
from tracelab.valgrind.process import (
    VALGRIND_OUT_OF_MEMORY,
    clean_valgrind_log,
    program_stderr,
    read_whole_lines,
    run_valgrind,
    valgrind_limits,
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
CANCELLED = "The Callgrind profile was cancelled."
KILLED_BEFORE_DUMP = (
    "Callgrind was killed before it could write its profile (the program may ignore SIGTERM)"
)


BIND_NOW_ENV = "LD_BIND_NOW"


def callgrind_env(*, bind_now: bool) -> dict[str, str]:
    """The inherited environment with ``LD_BIND_NOW=1`` set, or with it removed (so a
    server started with it set still profiles lazy binding when asked)."""
    env = {key: value for key, value in os.environ.items() if key != BIND_NOW_ENV}
    if bind_now:
        env[BIND_NOW_ENV] = "1"
    return env


UNRELIABLE_CALL_GRAPH_MACHINES = frozenset({"aarch64", "arm64"})
"""Machines where Valgrind mistakes plain branches for calls (see the module docstring)."""
OUT_OF_MEMORY = "Callgrind ran out of memory and stopped before writing a profile."
ARM64_OUT_OF_MEMORY_HINT = (
    " On arm64, Callgrind mistakes plain branches for calls, so a loop that runs millions"
    " of times without a conditional test, such as for (;;), fills its call stack."
)


def call_graph_reliable(machine: str | None = None) -> bool:
    """Whether Callgrind's call counts and call graph are exact on ``machine`` (default:
    this host)."""
    return (machine or platform.machine()).lower() not in UNRELIABLE_CALL_GRAPH_MACHINES


def callgrind_argv(binary: Path, out: Path, log: Path, *, simulate_cache: bool) -> list[str]:
    return [
        "valgrind",
        *CALLGRIND_FLAGS,
        *(CACHE_FLAGS if simulate_cache else ()),
        f"--callgrind-out-file={out}",
        f"--log-file={log}",
        str(binary),
    ]


def _execute(
    binary: Path,
    workdir: Path,
    stdin: str | None,
    settings: Settings,
    *,
    simulate_cache: bool,
    bind_now: bool,
    cancel_event: threading.Event | None = None,
) -> ProfileResponse:
    stdin_path = None
    if stdin:
        stdin_path = workdir / "stdin.txt"
        stdin_path.write_text(stdin, encoding="utf-8")
    out, log = workdir / "callgrind.out", workdir / "callgrind.log"
    stdout, stderr = workdir / "stdout.txt", workdir / "stderr.txt"
    run = run_valgrind(
        callgrind_argv(binary, out, log, simulate_cache=simulate_cache),
        workdir,
        stdin_path,
        stdout,
        stderr,
        timeout=settings.profile_timeout_sec,
        grace=DUMP_GRACE_SEC,
        env=callgrind_env(bind_now=bind_now),
        limits=valgrind_limits(settings),
        cancel_event=cancel_event,
    )
    if run.cancelled:
        return ProfileResponse(status="error", detail=CANCELLED, bind_now=bind_now)

    cap = settings.max_captured_output_bytes
    reliable = call_graph_reliable()
    raw_log, raw_stderr = read_capped(log, cap), read_capped(stderr, cap)
    common = {
        "stdout": read_capped(stdout, cap),
        "stderr": program_stderr(raw_stderr),
        "log": clean_valgrind_log(raw_log, workdir, drop_prefixes=CALLGRIND_LOG_NOISE),
        "call_graph_reliable": reliable,
        "bind_now": bind_now,
    }
    profile = parse_callgrind(read_whole_lines(out, MAX_PROFILE_BYTES))
    reduction = reduce_profile(profile, SOURCE_NAME)
    cache = None
    if simulate_cache:
        cache = parse_cache_geometry(profile.descs) or CACHE_GEOMETRY.model_copy(deep=True)

    dumped = profile.totals is not None or bool(profile.self_costs)
    if not run.timed_out and not dumped and VALGRIND_OUT_OF_MEMORY in raw_log + raw_stderr:
        hint = "" if reliable else ARM64_OUT_OF_MEMORY_HINT
        return ProfileResponse(status="error", detail=OUT_OF_MEMORY + hint, **common)
    detail = None
    if run.timed_out and not dumped:
        detail = f"Callgrind exceeded {settings.profile_timeout_sec:g}s. {KILLED_BEFORE_DUMP}."
    elif run.timed_out:
        detail = (
            f"Callgrind exceeded {settings.profile_timeout_sec:g}s and was stopped; "
            "costs up to the cut-off are shown."
        )
    elif not reduction.complete:
        detail = "The Callgrind profile was cut off; only the costs read are shown."

    return ProfileResponse(
        status="timeout" if run.timed_out else "completed",
        detail=detail,
        exit_code=run.exit_code,
        signal=run.signal,
        **common,
        complete=reduction.complete,
        cache=cache,
        totals=reduction.totals,
        user_self=reduction.user_self,
        functions=reduction.functions,
        functions_dropped=reduction.functions_dropped,
        lines=reduction.lines,
    )


def run_callgrind(
    code: str,
    stdin: str | None,
    simulate_cache: bool,
    settings: Settings,
    bind_now: bool = True,
    *,
    cancel_event: threading.Event | None = None,
) -> ProfileResponse:
    """Compile ``code`` in a private workspace and profile one run with Callgrind;
    setting ``cancel_event`` stops Valgrind."""
    if not code.strip():
        return ProfileResponse(
            status="compile_error", compile_error=EMPTY_PROFILE_MESSAGE, bind_now=bind_now
        )
    if cancel_event is not None and cancel_event.is_set():
        return ProfileResponse(status="error", detail=CANCELLED, bind_now=bind_now)
    try:
        with session_workspace(settings.workspace_root, prefix="profile-") as workdir:
            # Profile the program as written: never link the journal shim.
            compiled = compile_c(
                code, workdir, settings, instrument=False, cancel_event=cancel_event
            )
            if compiled.cancelled:
                return ProfileResponse(status="error", detail=CANCELLED, bind_now=bind_now)
            if not compiled.ok:
                return ProfileResponse(
                    status="compile_error", compile_error=compiled.diagnostics, bind_now=bind_now
                )
            return _execute(
                compiled.binary_path,
                workdir,
                stdin,
                settings,
                simulate_cache=simulate_cache,
                bind_now=bind_now,
                cancel_event=cancel_event,
            )
    except Exception as exc:
        # The exception text may name sandbox paths: it stays in the server log.
        logger.exception("callgrind profile failed")
        return ProfileResponse(
            status="error",
            detail=f"Internal Callgrind profile error ({type(exc).__name__}).",
            bind_now=bind_now,
        )
