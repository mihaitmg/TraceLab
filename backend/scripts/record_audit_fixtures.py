"""Re-record the frontend audit fixtures from real Memcheck runs (needs gcc + valgrind).

Usage: ``uv run python scripts/record_audit_fixtures.py OUTPUT.json``

Each fixture is :func:`~tracelab.valgrind.runner.run_memcheck` of one C program, with
the sandbox workspace path replaced by ``/w`` in every string, written as sorted JSON.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from tracelab.config import Settings
from tracelab.valgrind.runner import run_memcheck

C_FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "c"
PROGRAMS: dict[str, str] = {
    "leak_and_uaf": (C_FIXTURES / "leak_and_uaf.c").read_text(),
    "categories": (C_FIXTURES / "memcheck_categories.c").read_text(),
    "clean": "int main(void) { return 0; }\n",
    "compile_error": "int main(void) { return x; }\n",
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
    with tempfile.TemporaryDirectory(prefix="tracelab-audit-fixtures-") as root:
        settings = Settings(workspace_root=Path(root))
        workspace = re.compile(rf"{re.escape(root)}(?:/audit-[^/\s:]+)?")
        return {
            name: scrub(run_memcheck(code, None, settings).model_dump(mode="json"), workspace)
            for name, code in PROGRAMS.items()
        }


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
