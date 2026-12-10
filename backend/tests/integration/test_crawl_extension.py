"""Struct closures read by the in-GDB extension: the same graphs, far fewer MI reads."""

from __future__ import annotations

from typing import Any

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import ExecutionSnapshot
from tracelab.gdb.mi_transport import MiTransport
from tracelab.trace.engine import TraceEngine

from .conftest import fixture_source

pytestmark = pytest.mark.integration

STRUCT_FIXTURES = [
    "avl_rotations.c",
    "doubly_list.c",
    "circular_list.c",
    "dsu_nodes.c",
    "dijkstra.c",
    "leak_and_uaf.c",
    "untracked_tables.c",
]


def _run(
    name: str, settings: Settings, *, extension: bool, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[Any], list[str]]:
    sent: list[str] = []
    original = MiTransport.send_many

    def spy(self: MiTransport, commands: list[str]) -> list[int]:
        batch = list(commands)
        sent.extend(batch)
        return original(self, batch)

    with monkeypatch.context() as patch:
        patch.setattr(MiTransport, "send_many", spy)
        engine = TraceEngine(settings.model_copy(update={"gdb_extension_reads": extension}))
        events = list(engine.run(fixture_source(name)))
    return events, sent


def _heap_view(event: Any) -> dict[str, Any]:
    """What the crawl decides: graphs, arrays, heap accounting and memory diagnostics."""
    if not isinstance(event, ExecutionSnapshot):
        dumped: dict[str, Any] = event.model_dump()
        return dumped
    return event.model_dump(
        include={"step", "line", "graph", "logical_graph", "arrays", "heap", "memory_warnings"}
    )


@pytest.mark.parametrize("name", STRUCT_FIXTURES)
def test_extension_crawl_matches_the_mi_crawl(
    name: str, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy, _ = _run(name, settings, extension=False, monkeypatch=monkeypatch)
    live, sent = _run(name, settings, extension=True, monkeypatch=monkeypatch)
    assert [_heap_view(e) for e in live] == [_heap_view(e) for e in legacy]
    assert any(command.startswith("-tracelab-crawl") for command in sent)


def test_struct_derefs_leave_the_mi_channel(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, legacy = _run("avl_rotations.c", settings, extension=False, monkeypatch=monkeypatch)
    _, live = _run("avl_rotations.c", settings, extension=True, monkeypatch=monkeypatch)

    def derefs(sent: list[str]) -> int:
        return sum(1 for c in sent if c.startswith('-data-evaluate-expression "*(('))

    assert derefs(legacy) > 1_000
    assert derefs(live) == 0
    crawls = sum(1 for c in live if c.startswith("-tracelab-crawl"))
    assert 0 < crawls < derefs(legacy) // 4
