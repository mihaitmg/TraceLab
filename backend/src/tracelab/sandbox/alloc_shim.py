"""The allocator journal shim: which symbols it wraps, and where its object file lives.

Trace binaries link ``shim/alloc_journal.c`` (compiled once, without debug info) with
``-Wl,--wrap=<sym>`` for :data:`WRAPPED_SYMBOLS`. The container image prebuilds the
object per architecture (``python -m tracelab.sandbox.alloc_shim --build <dest>``) and
points ``TRACELAB_ALLOC_SHIM_OBJECT`` at it; a development checkout builds it lazily
under ``<workspace_root>/.alloc-shim/``. Valgrind audits never link it.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import subprocess
import sys
import tempfile
import threading
from importlib import resources
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings

logger = logging.getLogger(__name__)

WRAPPED_SYMBOLS: tuple[str, ...] = (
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
)
JOURNAL_ENV = "TRACELAB_ALLOC_JOURNAL"
JOURNAL_NAME = "alloc.journal"
SHIM_CFLAGS: tuple[str, ...] = (
    "-c",
    "-std=c11",
    "-D_GNU_SOURCE",
    "-O2",
    "-g0",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-fno-omit-frame-pointer",
)
BUILD_TIMEOUT_SEC = 60.0

_build_lock = threading.Lock()
_built: dict[Path, Path | None] = {}


def shim_source() -> bytes:
    return resources.files("tracelab.sandbox").joinpath("shim/alloc_journal.c").read_bytes()


def shim_link_flags() -> list[str]:
    return ["-Wl," + ",".join(f"--wrap={symbol}" for symbol in WRAPPED_SYMBOLS)]


def defines_wrapped_symbol(source: CSourceIndex) -> str | None:
    """The first wrapped symbol the user's program defines itself, if any.

    Such a program replaces the allocator (or part of it); wrapping would redirect its
    own definition, so it is compiled uninstrumented.
    """
    defined = source.defined_functions
    for symbol in WRAPPED_SYMBOLS:
        if symbol in defined or f"__wrap_{symbol}" in defined or f"__real_{symbol}" in defined:
            return symbol
    return None


def build_shim_object(dest: Path) -> None:
    """Compile the shim into ``dest`` atomically (temp file, then ``os.replace``)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".build-") as scratch:
        source = Path(scratch) / "alloc_journal.c"
        source.write_bytes(shim_source())
        output = Path(scratch) / "alloc_journal.o"
        proc = subprocess.run(
            ["gcc", *SHIM_CFLAGS, "-o", str(output), str(source)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=BUILD_TIMEOUT_SEC,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"allocator shim build failed: {proc.stderr.strip()}")
        os.replace(output, dest)


def shim_object(settings: Settings) -> Path | None:
    """The shim object to link into trace binaries, or ``None`` when unavailable."""
    configured = settings.alloc_shim_object
    if configured is not None:
        if configured.is_file():
            return configured
        logger.warning("allocator shim object %s is missing; tracing uninstrumented", configured)
        return None
    digest = hashlib.sha256(shim_source()).hexdigest()[:12]
    dest = settings.workspace_root / ".alloc-shim" / f"alloc_journal-{digest}.o"
    with _build_lock:
        if dest in _built:
            cached = _built[dest]
            return cached if cached is not None and cached.is_file() else None
        result: Path | None = dest
        if not dest.is_file():
            try:
                build_shim_object(dest)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                logger.exception("allocator shim build failed; tracing uninstrumented")
                result = None
        _built[dest] = result
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the TraceLab allocator journal shim")
    parser.add_argument("--build", type=Path, required=True, metavar="DEST")
    args = parser.parse_args(argv)
    try:
        build_shim_object(args.build)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
