"""Single-pass Valgrind Memcheck audit.

One Valgrind process produces everything the audit needs:

* ``--xml-file``           error and loss records (parsed even when truncated),
* ``--xtree-memory-file``  exact allocation totals (XML mode suppresses the text
                           ``HEAP SUMMARY``) and the per-line allocation sites,
* ``--log-file``           Valgrind's own warnings, prepended to the report.

Valgrind is exec'd through ``prlimit`` so its limits are in place before the
first instruction of the user program, and it runs in its own process group so
a timeout kills the whole tree deterministically.
"""

from __future__ import annotations

import logging
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.limits import ProcessLimits, terminate_process
from tracelab.sandbox.workspace import session_workspace
from tracelab.valgrind.report import render_report
from tracelab.valgrind.text_summary import (
    parse_text_summary,
    strip_pid_prefixes,
)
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
TRUNCATION_MARKER = "\n[output truncated]"
_REPORT_NOTICES = ("xtree memory report:",)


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


def memcheck_argv(binary: Path, artifacts: _Artifacts, settings: Settings) -> list[str]:
    limits = ProcessLimits(
        address_space_bytes=settings.valgrind_address_space_bytes,
        cpu_sec=settings.inferior_cpu_sec,
        extra_procs=settings.inferior_max_procs,
        max_file_bytes=settings.inferior_max_file_bytes,
    )
    return [
        *limits.prlimit_argv(),
        "valgrind",
        *MEMCHECK_FLAGS,
        f"--xml-file={artifacts.xml}",
        f"--log-file={artifacts.log}",
        f"--xtree-memory-file={artifacts.xtree}",
        str(binary),
    ]


def read_capped(path: Path, limit: int) -> str:
    """Read at most ``limit`` bytes of ``path`` as text, marking any truncation."""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return ""
    text = data[:limit].decode("utf-8", errors="replace")
    return text + TRUNCATION_MARKER if len(data) > limit else text


def clean_valgrind_log(raw: str, workdir: Path) -> str:
    """Valgrind's own messages without PID prefixes, sandbox paths or report notices."""
    lines = [
        line.replace(f"{workdir}/", "")
        for line in strip_pid_prefixes(raw).splitlines()
        if not line.startswith(_REPORT_NOTICES)
    ]
    return "\n".join(lines).strip()


def _signal_name(returncode: int) -> str:
    try:
        return signal.Signals(-returncode).name
    except ValueError:
        return f"SIG{-returncode}"


def _execute(
    binary: Path, workdir: Path, stdin: str | None, settings: Settings, *, code: str = ""
) -> AuditResponse:
    artifacts = _Artifacts.in_dir(workdir, stdin)
    argv = memcheck_argv(binary, artifacts, settings)
    stdin_target = artifacts.stdin or Path("/dev/null")
    with (
        stdin_target.open("rb") as fin,
        artifacts.stdout.open("wb") as fout,
        artifacts.stderr.open("wb") as ferr,
    ):
        proc = subprocess.Popen(
            argv, cwd=workdir, stdin=fin, stdout=fout, stderr=ferr, start_new_session=True
        )
    timed_out = False
    try:
        proc.wait(timeout=settings.valgrind_timeout_sec)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        terminate_process(proc)

    cap = settings.max_captured_output_bytes
    parsed = parse_memcheck_xml(read_capped(artifacts.xml, 1 << 26), SOURCE_NAME)
    raw_log = clean_valgrind_log(read_capped(artifacts.log, cap), workdir)
    text_heap, text_leaks = parse_text_summary(raw_log)
    xtree = parse_xtree_memory(read_capped(artifacts.xtree, 1 << 24), SOURCE_NAME, source=code)
    heap = xtree.totals or text_heap
    leaks = parsed.leak_summary
    if not parsed.complete and text_leaks is not None:
        leaks = text_leaks

    exit_code: int | None = None
    signal_name: str | None = None
    if not timed_out and proc.returncode is not None:
        if proc.returncode < 0:
            signal_name = _signal_name(proc.returncode)
        else:
            exit_code = proc.returncode

    response = AuditResponse(
        status="timeout" if timed_out else "completed",
        detail=(
            f"Memcheck exceeded {settings.valgrind_timeout_sec:g}s and was stopped; "
            "only diagnostics reported before the cut-off are shown."
            if timed_out
            else None
        ),
        exit_code=exit_code,
        signal=signal_name,
        stdout=read_capped(artifacts.stdout, cap),
        stderr=read_capped(artifacts.stderr, cap),
        errors=parsed.diagnostics,
        leak_summary=leaks,
        heap_sites=xtree.sites,
    )
    if heap is not None:
        response.heap_summary = heap
    response.log = render_report(
        response.errors, response.heap_summary, response.leak_summary, preamble=raw_log
    )
    response.is_clean = (
        not timed_out
        and signal_name is None
        and not response.errors
        and response.leak_summary.total_leaked_bytes == 0
        and response.heap_summary.in_use_at_exit_bytes == 0
    )
    return response


def run_memcheck(code: str, stdin: str | None, settings: Settings) -> AuditResponse:
    """Compile ``code`` in a private workspace and audit it with Memcheck."""
    if not code.strip():
        return AuditResponse(status="compile_error", compile_error=EMPTY_SOURCE_MESSAGE)
    try:
        with session_workspace(settings.workspace_root, prefix="audit-") as workdir:
            # Memcheck must see the program as written: never link the journal shim.
            compiled = compile_c(code, workdir, settings, instrument=False)
            if not compiled.ok:
                return AuditResponse(status="compile_error", compile_error=compiled.diagnostics)
            return _execute(compiled.binary_path, workdir, stdin, settings, code=code)
    except Exception as exc:
        logger.exception("memcheck audit failed")
        return AuditResponse(status="error", detail=f"Internal Memcheck audit error: {exc}")
