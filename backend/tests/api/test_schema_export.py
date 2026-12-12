"""JSON Schema export used for frontend contract generation."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from tracelab.contracts.schema import build_contract_schema

SCRIPT = Path(__file__).parents[2] / "scripts" / "export_schema.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_schema", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_schema_exposes_every_wire_contract() -> None:
    schema = build_contract_schema()
    assert schema["title"] == "TraceLabContracts"
    assert set(schema["properties"]) == {
        "traceEvent",
        "traceStart",
        "auditRequest",
        "auditResponse",
        "profileRequest",
        "profileResponse",
        "health",
    }
    defs = schema["$defs"]
    for name in (
        "ExecutionSnapshot",
        "CompletedEvent",
        "ErrorEvent",
        "CompileErrorEvent",
        "GraphNode",
        "ArraySnapshot",
        "AuditResponse",
        "ValgrindDiagnostic",
        "ProfileResponse",
        "CacheGeometry",
    ):
        assert name in defs
    union = defs["TraceEventMessage"]
    assert union["discriminator"]["propertyName"] == "event"
    assert set(union["discriminator"]["mapping"]) == {
        "snapshot",
        "completed",
        "error",
        "compile_error",
    }


def test_server_models_require_defaulted_fields_but_requests_do_not() -> None:
    defs = build_contract_schema()["$defs"]
    assert "arrays" in defs["ExecutionSnapshot"]["required"]
    assert "occurrences" in defs["ValgrindDiagnostic"]["required"]
    assert defs["TraceStartRequest"]["required"] == ["code"]
    assert defs["AuditRequest"]["required"] == ["code"]


def test_every_reference_resolves() -> None:
    schema = build_contract_schema()
    text = json.dumps(schema)
    refs = {part.split('"')[0] for part in text.split('"$ref": "#/$defs/')[1:]}
    assert refs <= set(schema["$defs"])


def test_script_writes_deterministic_output(tmp_path: Path) -> None:
    module = _load_script()
    out = tmp_path / "build" / "contracts.schema.json"
    assert module.main(["export_schema.py", str(out)]) == 0
    first = out.read_text()
    assert module.main(["export_schema.py", str(out)]) == 0
    assert out.read_text() == first
    assert json.loads(first) == build_contract_schema()


def test_script_prints_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    module = _load_script()
    assert module.main(["export_schema.py"]) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "TraceLabContracts"
