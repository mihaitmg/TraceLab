"""Re-record the frontend profile fixtures from real Callgrind runs (needs gcc + valgrind).

Usage: ``uv run python scripts/record_profile_fixtures.py OUTPUT.json``

Each fixture is :func:`~tracelab.valgrind.profile_runner.run_callgrind` of one C program,
with the sandbox workspace path replaced by ``/w`` in every string, written as sorted JSON.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from tracelab.config import Settings
from tracelab.valgrind.profile_runner import run_callgrind

C_FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "c"
PROGRAMS: dict[str, tuple[str, bool, float]] = {
    # name: (source, simulate_cache, profile_timeout_sec)
    "recursion": ((C_FIXTURES / "profile_recursion.c").read_text(), False, 15.0),
    "cache": ((C_FIXTURES / "profile_cache_traversal.c").read_text(), True, 15.0),
    "timeout": ((C_FIXTURES / "profile_spin.c").read_text(), False, 1.0),
    "compile_error": ("int main(void) { return x; }\n", False, 15.0),
}


def scrub(value: Any, workspace: re.Pattern[str]) -> Any:
    """``value`` with every workspace path in its strings replaced by ``/w``."""
    if isinstance(value, str):
        return workspace.sub("/w", value)
    if isinstance(value, list):
        return [scrub(item, workspace) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item, workspace) for key, item in value.items()}
    return value


def record() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="tracelab-profile-fixtures-") as root:
        workspace = re.compile(rf"{re.escape(root)}(?:/profile-[^/\s:]+)?")
        recorded: dict[str, Any] = {}
        for name, (code, simulate_cache, timeout) in PROGRAMS.items():
            settings = Settings(workspace_root=Path(root), profile_timeout_sec=timeout)
            response = run_callgrind(code, None, simulate_cache, settings)
            recorded[name] = scrub(response.model_dump(mode="json"), workspace)
        return recorded


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write(__doc__ or "")
        return 2
    out = Path(argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
