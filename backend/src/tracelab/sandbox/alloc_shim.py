"""The allocator journal shim: which symbols it wraps, and where its object file lives.

Trace binaries link one object built from ``shim/alloc_journal.c`` (the wrappers,
without debug info) and ``shim/alloc_journal_spill.c`` (the spill hook, with debug info
so GDB can read its argument), with ``-Wl,--wrap=<sym>`` for :data:`WRAPPED_SYMBOLS`.
The container image prebuilds the object per architecture
(``python -m tracelab.sandbox.alloc_shim --build <dest>``) and points
``TRACELAB_ALLOC_SHIM_OBJECT`` at it; a development checkout builds it lazily under
``<workspace_root>/.alloc-shim/``. Valgrind audits never link it.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import platform
import subprocess
import sys
import tempfile
import threading
from collections.abc import Collection
from importlib import resources
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings

logger = logging.getLogger(__name__)

SHIM_CACHE_DIR = ".alloc-shim"
"""Where dev builds cache the shim object, under ``workspace_root`` (never a session)."""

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
ALLOCATOR_SYMBOLS = frozenset(
    {"malloc", "calloc", "realloc", "reallocarray", "free", "aligned_alloc", "posix_memalign"}
)
"""The allocator itself: a program that defines one of these replaces the allocator."""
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
HOOK_CFLAGS: tuple[str, ...] = ("-c", "-std=c11", "-O0", "-g", "-Wall", "-Wextra", "-Werror")
"""The spill hook: ``-O0 -g`` keeps ``hdr`` readable at the breakpoint on every arch."""
SHIM_FILES: tuple[str, ...] = ("alloc_journal.h", "alloc_journal.c", "alloc_journal_spill.c")
BUILD_TIMEOUT_SEC = 60.0

_build_lock = threading.Lock()


def shim_sources() -> dict[str, bytes]:
    """Every file the shim object is built from, by name."""
    shim = resources.files("tracelab.sandbox").joinpath("shim")
    return {name: shim.joinpath(name).read_bytes() for name in SHIM_FILES}


def shim_link_flags(unwrapped: Collection[str] = ()) -> list[str]:
    """``-Wl,--wrap=…`` for every wrapped symbol except ``unwrapped``."""
    return [
        "-Wl,"
        + ",".join(f"--wrap={symbol}" for symbol in WRAPPED_SYMBOLS if symbol not in unwrapped)
    ]


def defines_wrapped_symbol(source: CSourceIndex) -> str | None:
    """The first wrapped symbol that makes the program impossible to instrument, if any.

    A program defining an allocator symbol replaces the allocator; wrapping would redirect
    its own definition. One defining ``__wrap_<sym>`` itself would clash with the shim's.
    Either is compiled uninstrumented.
    """
    defined = source.defined_functions
    for symbol in WRAPPED_SYMBOLS:
        if f"__wrap_{symbol}" in defined:
            return symbol
        if symbol in ALLOCATOR_SYMBOLS and {symbol, f"__real_{symbol}"} & defined:
            return symbol
    return None


def user_defined_wrappers(source: CSourceIndex) -> frozenset[str]:
    """Ownership-transfer symbols (``strdup``, ``getline``, …) to link without ``--wrap``:
    those the program defines itself, and ``asprintf`` beside a user ``vasprintf``.

    The user's own version allocates through the wrapped ``malloc``, so tracking stays
    exact. The shim's ``asprintf`` formats through ``vasprintf``, which nothing provides
    once that wrap is gone; libc's then runs unwrapped and its blocks are untracked.
    """
    defined = source.defined_functions
    unwrapped = {
        symbol
        for symbol in WRAPPED_SYMBOLS
        if symbol not in ALLOCATOR_SYMBOLS and {symbol, f"__real_{symbol}"} & defined
    }
    if "vasprintf" in unwrapped:
        unwrapped.add("asprintf")
    return frozenset(unwrapped)


def build_shim_object(dest: Path) -> None:
    """Compile the shim into ``dest`` atomically (temp file, then ``os.replace``)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".build-") as scratch:
        work = Path(scratch)
        for name, data in shim_sources().items():
            (work / name).write_bytes(data)
        wrappers, hook, output = work / "wrappers.o", work / "hook.o", work / "alloc_journal.o"
        _gcc(*SHIM_CFLAGS, "-o", str(wrappers), str(work / "alloc_journal.c"))
        _gcc(*HOOK_CFLAGS, "-o", str(hook), str(work / "alloc_journal_spill.c"))
        _gcc("-r", "-nostdlib", "-o", str(output), str(wrappers), str(hook))
        os.replace(output, dest)


def _gcc(*args: str) -> None:
    proc = subprocess.run(
        ["gcc", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_SEC,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"allocator shim build failed: {proc.stderr.strip()}")


def shim_object(settings: Settings) -> Path | None:
    """The shim object to link into trace binaries, or ``None`` when unavailable."""
    configured = settings.alloc_shim_object
    if configured is not None:
        if configured.is_file():
            return configured
        logger.warning("allocator shim object %s is missing; tracing uninstrumented", configured)
        return None
    try:
        sources = shim_sources()
        # The object depends on how and for what it is built, not only on its sources.
        build = "\0".join((*SHIM_CFLAGS, *HOOK_CFLAGS, platform.machine())).encode()
        digest = hashlib.sha256(
            b"".join(name.encode() + b"\0" + data for name, data in sorted(sources.items()))
            + b"\0"
            + build
        ).hexdigest()[:12]
    except OSError:
        logger.exception("allocator shim source unreadable; tracing uninstrumented")
        return None
    dest = settings.workspace_root / SHIM_CACHE_DIR / f"alloc_journal-{digest}.o"
    with _build_lock:
        if dest.is_file():
            return dest
        # First use, a cleaned workspace, or a failed build, which is never remembered.
        try:
            build_shim_object(dest)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            logger.exception("allocator shim build failed; tracing uninstrumented")
            return None
        return dest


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
