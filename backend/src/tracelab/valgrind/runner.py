"""Single-pass Valgrind Memcheck audit.

One Valgrind process produces everything the audit needs:

* ``--xml-file``           error and loss records (parsed even when truncated),
* ``--xtree-memory-file``  exact allocation totals (XML mode suppresses the text
                           ``HEAP SUMMARY``) and the per-line allocation sites,
* ``--log-file``           Valgrind's own warnings, prepended to the report.

``process.run_valgrind`` puts the inferior's limits on Valgrind before the first
instruction of the user program and runs it in its own process group, so a timeout or
a cancellation kills the whole tree deterministically.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse, AuditStatus
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.output import read_capped
from tracelab.sandbox.workspace import session_workspace
from tracelab.valgrind.process import (
    VALGRIND_OUT_OF_MEMORY,
    clean_valgrind_log,
    program_stderr,
    read_whole_lines,
    run_valgrind,
    valgrind_limits,
)
from tracelab.valgrind.report import render_report
from tracelab.valgrind.text_summary import parse_text_summary
from tracelab.valgrind.xml_parser import parse_memcheck_xml
from tracelab.valgrind.xtree_memory import parse_xtree_memory

logger = logging.getLogger(__name__)

MEMCHECK_FLAGS: tuple[str, ...] = (
    "--tool=memcheck",
    "--leak-check=full",
    "--show-leak-kinds=all",
    "--track-origins=yes",
    "--num-callers=24",
    "--error-limit=yes",
    "--child-silent-after-fork=yes",
    "--vgdb=no",
    "--xml=yes",
    "--xtree-memory=full",
)
EMPTY_SOURCE_MESSAGE = "No C source code was provided for the Memcheck audit."
_REPORT_NOTICES = ("xtree memory report:",)
OUT_OF_MEMORY = "Memcheck ran out of memory and stopped before finishing its report."
REPORT_CUT_OFF = "The Memcheck report was cut off; only the diagnostics read are shown."
CANCELLED = "The Memcheck audit was cancelled."


@dataclass(frozen=True, slots=True)
class _Artifacts:
    xml: Path
    log: Path
    xtree: Path
    stdout: Path
    stderr: Path
    stdin: Path | None

    @classmethod
    def in_dir(cls, workdir: Path, stdin: str | None) -> _Artifacts:
        stdin_path = None
        if stdin:
            stdin_path = workdir / "stdin.txt"
            stdin_path.write_text(stdin, encoding="utf-8")
        return cls(
            xml=workdir / "memcheck.xml",
            log=workdir / "memcheck.log",
            xtree=workdir / "xtmemory.kcg",
            stdout=workdir / "stdout.txt",
            stderr=workdir / "stderr.txt",
            stdin=stdin_path,
        )


def memcheck_argv(binary: Path, artifacts: _Artifacts) -> list[str]:
    return [
        "valgrind",
        *MEMCHECK_FLAGS,
        f"--xml-file={artifacts.xml}",
        f"--log-file={artifacts.log}",
        f"--xtree-memory-file={artifacts.xtree}",
        str(binary),
    ]


def _execute(
    binary: Path,
    workdir: Path,
    stdin: str | None,
    settings: Settings,
    *,
    code: str = "",
    cancel_event: threading.Event | None = None,
) -> AuditResponse:
    artifacts = _Artifacts.in_dir(workdir, stdin)
    run = run_valgrind(
        memcheck_argv(binary, artifacts),
        workdir,
        artifacts.stdin,
        artifacts.stdout,
        artifacts.stderr,
        timeout=settings.valgrind_timeout_sec,
        limits=valgrind_limits(settings),
        cancel_event=cancel_event,
    )
    if run.cancelled:
        return AuditResponse(status="error", detail=CANCELLED)
    timed_out = run.timed_out

    cap = settings.max_captured_output_bytes
    parsed = parse_memcheck_xml(read_capped(artifacts.xml, 1 << 26), SOURCE_NAME)
    raw_log, raw_stderr = read_capped(artifacts.log, cap), read_capped(artifacts.stderr, cap)
    log = clean_valgrind_log(raw_log, workdir, drop_prefixes=_REPORT_NOTICES)
    text_heap, text_leaks = parse_text_summary(log)
    xtree = parse_xtree_memory(read_whole_lines(artifacts.xtree, 1 << 24), SOURCE_NAME, source=code)
    heap = xtree.totals or text_heap
    leaks = parsed.leak_summary
    if not parsed.complete and text_leaks is not None:
        leaks = text_leaks
    # A whole report closes its XML and ends its xtree with the heap totals.
    whole = parsed.complete and heap is not None
    # Only a report Valgrind did not finish can be cut by its out-of-memory stop: the
    # program's own stderr may print the same words.
    out_of_memory = not whole and VALGRIND_OUT_OF_MEMORY in raw_log + raw_stderr

    status: AuditStatus = "completed"
    detail = None
    if timed_out:
        status = "timeout"
        detail = (
            f"Memcheck exceeded {settings.valgrind_timeout_sec:g}s and was stopped; "
            "only diagnostics reported before the cut-off are shown."
        )
    elif out_of_memory:
        status, detail = "error", OUT_OF_MEMORY
    elif not whole:
        detail = REPORT_CUT_OFF

    response = AuditResponse(
        status=status,
        detail=detail,
        exit_code=run.exit_code,
        signal=run.signal,
        stdout=read_capped(artifacts.stdout, cap),
        stderr=program_stderr(raw_stderr),
        errors=parsed.diagnostics,
        leak_summary=leaks,
        heap_sites=xtree.sites,
    )
    if heap is not None:
        response.heap_summary = heap
    response.log = render_report(
        response.errors, response.heap_summary, response.leak_summary, preamble=log
    )
    response.is_clean = (
        status == "completed"
        and whole
        and run.signal is None
        and not response.errors
        and response.leak_summary.total_leaked_bytes == 0
        and response.heap_summary.in_use_at_exit_bytes == 0
    )
    return response


def run_memcheck(
    code: str,
    stdin: str | None,
    settings: Settings,
    *,
    cancel_event: threading.Event | None = None,
) -> AuditResponse:
    """Compile ``code`` in a private workspace and audit it with Memcheck; setting
    ``cancel_event`` stops Valgrind."""
    if not code.strip():
        return AuditResponse(status="compile_error", compile_error=EMPTY_SOURCE_MESSAGE)
    if cancel_event is not None and cancel_event.is_set():
        return AuditResponse(status="error", detail=CANCELLED)
    try:
        with session_workspace(settings.workspace_root, prefix="audit-") as workdir:
            # Memcheck must see the program as written: never link the journal shim.
            compiled = compile_c(
                code, workdir, settings, instrument=False, cancel_event=cancel_event
            )
            if compiled.cancelled:
                return AuditResponse(status="error", detail=CANCELLED)
            if not compiled.ok:
                return AuditResponse(status="compile_error", compile_error=compiled.diagnostics)
            return _execute(
                compiled.binary_path,
                workdir,
                stdin,
                settings,
                code=code,
                cancel_event=cancel_event,
            )
    except Exception as exc:
        # The exception text may name sandbox paths: it stays in the server log.
        logger.exception("memcheck audit failed")
        return AuditResponse(
            status="error", detail=f"Internal Memcheck audit error ({type(exc).__name__})."
        )
