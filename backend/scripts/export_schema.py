"""Write the wire-contract JSON Schema consumed by the frontend type generator.

Usage: ``uv run python scripts/export_schema.py [OUTPUT]`` (default: stdout).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from tracelab.contracts.schema import build_contract_schema


def render() -> str:
    return json.dumps(build_contract_schema(), indent=2, sort_keys=False) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if len(argv) > 1:
        out = Path(argv[1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
