"""The in-GDB Python extension: hardened start, loading and handshake."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import ErrorEvent
from tracelab.gdb import session as session_module
from tracelab.gdb.ext import PROTOCOL
from tracelab.gdb.extension import CrawlRoot
from tracelab.gdb.mi_transport import mi_quote
from tracelab.gdb.session import GdbSession
from tracelab.sandbox.compiler import compile_c
from tracelab.sandbox.workspace import session_workspace
from tracelab.trace.engine import TraceEngine

from .conftest import fixture_source

pytestmark = pytest.mark.integration

SIMPLE = "int main(void) { int x = 1; return x - 1; }\n"


def test_session_loads_extension(settings: Settings) -> None:
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(SIMPLE, workdir, settings)
        assert compiled.ok, compiled.diagnostics
        with GdbSession(compiled.binary_path, settings) as session:
            session.start()
            info = session.extension.hello()
    assert info.protocol == PROTOCOL
    assert info.pointer_size in (4, 8)
    assert info.gdb_version
    assert info.python_version


def test_embedded_gdb_script_is_not_auto_loaded(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "autoload-ran"
    control = tmp_path / "autoload-control"
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(fixture_source("gdb_autoload_script.c"), workdir, settings)
        assert compiled.ok, compiled.diagnostics
        # Control: a GDB that trusts the binary does run the embedded script.
        subprocess.run(
            ["gdb", "-nx", "-batch", "-iex", "set auto-load safe-path /", compiled.binary_path],
            env={**os.environ, "TRACELAB_TEST_MARKER": str(control)},
            check=True,
            capture_output=True,
            timeout=30,
        )
        assert control.read_text() == "ran"
        monkeypatch.setenv("TRACELAB_TEST_MARKER", str(marker))
        with GdbSession(compiled.binary_path, settings) as session:
            session.start()
            shown = "".join(session.console("show auto-load python-scripts"))
            session.run_to_exit()
    assert not marker.exists()
    assert "off" in shown.lower()


def test_broken_extension_is_a_debugger_error(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = tmp_path / "broken_ext.py"
    broken.write_text("raise RuntimeError('no MI commands here')\n")
    monkeypatch.setattr(session_module, "EXTENSION_PATH", broken)
    events = list(TraceEngine(settings).run(SIMPLE))
    assert len(events) == 1
    error = events[0]
    assert isinstance(error, ErrorEvent)
    assert error.error_type == "DebuggerError"
    assert "GDB Python extension unavailable" in error.detail


def test_crawl_texts_match_gdb_prints_and_follow_const_links(settings: Settings) -> None:
    source = fixture_source("crawl_decoding.c")
    stop_line = next(n for n, t in enumerate(source.splitlines(), 1) if "stop here" in t)
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(source, workdir, settings)
        assert compiled.ok, compiled.diagnostics
        with GdbSession(compiled.binary_path, settings) as session:
            session.start()
            assert session.command(f"-break-insert -t target.c:{stop_line}").ok
            session.execute("-exec-continue")
            head = int(session.command("-data-evaluate-expression head").payload["value"], 16)
            size = int(session.command("-data-evaluate-expression sizeof(*head)").payload["value"])
            reply = session.extension.crawl(
                [CrawlRoot(head, "struct item")], skip=(), max_nodes=16, low_guard=0x1000
            )
            # Breadth first through ``next`` (const) and ``peer`` (volatile) links.
            assert [b.address for b in reply.blocks] == [head, head + size, head + 2 * size]
            for block in reply.blocks:
                assert block.fields is not None
                exprs = [f"((struct item *){block.address})->{m}" for m in block.fields]
                results = session.commands(
                    [f"-data-evaluate-expression {mi_quote(e)}" for e in exprs]
                )
                printed = {
                    m: r.payload.get("value") for m, r in zip(block.fields, results, strict=True)
                }
                assert block.fields == printed
