"""Regenerate ``tracelab.json`` from Docker's default seccomp profile.

The upstream profile (pinned below) is kept unchanged except for one rule:
``personality(ADDR_NO_RANDOMIZE)``. GDB's ``disable-randomization`` needs it to
give every trace the same heap and stack addresses; Docker's default allows only
a few fixed personality values, so it would fail and addresses would drift
between runs. ``ptrace`` itself is already allowed upstream on kernels >= 4.8
(GDB only traces its own children).

Usage: python3 docker/seccomp/generate.py
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

UPSTREAM_TAG = "seccomp/v0.3.0"
UPSTREAM_URL = f"https://raw.githubusercontent.com/moby/profiles/{UPSTREAM_TAG}/seccomp/default.json"
ADDR_NO_RANDOMIZE = 0x0040000
OUTPUT = Path(__file__).with_name("tracelab.json")


def personality_rule(value: int) -> dict[str, object]:
    return {
        "names": ["personality"],
        "action": "SCMP_ACT_ALLOW",
        "args": [{"index": 0, "value": value, "op": "SCMP_CMP_EQ"}],
    }


def main() -> None:
    with urllib.request.urlopen(UPSTREAM_URL, timeout=30) as response:  # noqa: S310 - fixed https URL
        profile = json.load(response)

    rules = profile["syscalls"]
    insert_at = max(i for i, rule in enumerate(rules) if rule["names"] == ["personality"]) + 1
    rule = personality_rule(ADDR_NO_RANDOMIZE)
    if rule not in rules:
        rules.insert(insert_at, rule)

    OUTPUT.write_text(json.dumps(profile, indent="\t") + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT} ({len(rules)} rules, upstream {UPSTREAM_TAG})")


if __name__ == "__main__":
    main()
