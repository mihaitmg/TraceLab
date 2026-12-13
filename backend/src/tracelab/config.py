"""Runtime configuration: sandbox paths, resource limits and tracing budgets.

Every value is overridable through ``TRACELAB_*`` environment variables so the
same code runs in the hardened container, in CI runners and on a developer box.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRACELAB_", frozen=True)

    # ---------------------------------------------------------- sandbox
    workspace_root: Path = Field(
        default=Path("/sandbox/workspace"),
        description="tmpfs mount (exec,nosuid,nodev) where per-session dirs are created",
    )
    max_concurrent_sessions: int = Field(default=4, ge=1)
    """Upper bound on traces plus audits running at once; extra requests get ``ServerBusy``."""

    # ---------------------------------------------------------- API
    static_dir: Path | None = Field(
        default=None, description="Built frontend served at / when set (same-origin deployment)"
    )
    allowed_origins: tuple[str, ...] = Field(
        default=(),
        description="Extra browser origins allowed for CORS and the trace WebSocket "
        "(same-origin is always allowed)",
    )
    ws_start_timeout_sec: float = 30.0
    """How long a new trace socket may stay idle before sending its start request."""
    max_request_bytes: int = 256 * 1024

    # ---------------------------------------------------------- compiler
    compile_timeout_sec: float = 5.0
    gcc_flags: tuple[str, ...] = (
        "-g3",
        "-O0",
        "-fno-inline",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-Wall",
    )
    gcc_link_flags: tuple[str, ...] = ("-lm",)
    """Libraries passed after the source file, since the linker resolves them left to right."""
    alloc_shim_object: Path | None = None
    """Prebuilt allocator journal shim (the image sets it); unset builds it lazily."""
    alloc_journal_capacity: int = Field(default=65536, ge=64, le=1 << 24)
    """Allocator journal records per lap: GDB spills each full lap out of the file.

    Bounded well below 2**32: a record's 32-bit commit word holds its slot number."""

    alloc_journal_spill_max_records: int = Field(default=4 * 1024 * 1024, ge=0)
    """Journal records GDB may hold for the backend at once (40 B each): full laps are
    spilled out of the file while fewer than this many are unfetched; past it the journal
    overflows and is reported lost for the rest of the run."""

    # ---------------------------------------------------------- tracing budgets
    max_steps: int = 5000
    max_stack_frames: int = Field(default=12_000, ge=64)
    """Frames one stop may walk (any kind): a deeper stack ends the trace with an error."""
    session_timeout_sec: float = 60.0
    step_inactivity_timeout_sec: float = 3.0
    pipe_poll_sec: float = 0.0015

    # ---------------------------------------------------------- inspection caps
    max_array_elements: int = 256
    max_matrix_dim: int = 16
    max_struct_buffer_elements: int = 64
    max_graph_nodes: int = 48
    orphan_retention_steps: int = 3

    # ---------------------------------------------------------- leak detection
    leak_scan_max_bytes: int = 256 * 1024
    """Raw bytes one step may read to confirm a leak (globals plus opaque blocks)."""
    max_leaked_cards: int = 8
    """Leaked blocks drawn on the canvas (the newest ones)."""

    # ---------------------------------------------------------- inferior rlimits
    inferior_address_space_bytes: int = 512 * 1024 * 1024
    inferior_cpu_sec: int = 30
    inferior_max_procs: int = 64
    session_task_reserve: int = Field(default=24, ge=0)
    """Tasks added to every process limit for each *other* session slot: the kernel counts
    per UID, so a neighbour's GDB and program use up this session's own budget."""
    inferior_max_file_bytes: int = 16 * 1024 * 1024

    # ---------------------------------------------------------- debugger rlimits
    # GDB itself (Guile JIT, DWARF indexes, worker threads) needs far more address
    # space than the inferior; the inferior gets its own limits via exec-wrapper.
    debugger_address_space_bytes: int = 2 * 1024 * 1024 * 1024
    debugger_extra_threads: int = 32

    # ---------------------------------------------------------- valgrind
    valgrind_timeout_sec: float = 8.0
    valgrind_address_space_bytes: int = 1024 * 1024 * 1024
    """Memcheck keeps shadow memory for the client, so it needs more than the inferior."""
    profile_timeout_sec: float = Field(default=15.0, gt=0)
    """Wall clock for one Callgrind profile (cache simulation is ~3.5x slower than Ir
    only); a profile cut by it still returns the costs counted so far."""
    max_captured_output_bytes: int = 64 * 1024
    """Cap on compiler diagnostics, and on program stdout/stderr and Valgrind log text
    returned by an audit or a profile."""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
