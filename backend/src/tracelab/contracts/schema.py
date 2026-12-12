"""Single JSON Schema document for every wire contract.

The frontend generates its TypeScript types from this document, so the Pydantic
models stay the only source of truth. Server -> client models are exported in
*serialization* mode (fields with defaults are always present on the wire, so
they are required in TypeScript); client -> server models in *validation* mode
(defaults are optional to send).
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, Field, RootModel
from pydantic.json_schema import JsonSchemaMode, models_json_schema

from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.profile import ProfileResponse
from tracelab.contracts.protocol import (
    AuditRequest,
    HealthResponse,
    ProfileRequest,
    TraceStartRequest,
)
from tracelab.contracts.snapshot import SCHEMA_VERSION, TraceEvent

SCHEMA_ID = "https://tracelab.dev/schemas/contracts.json"


class TraceEventMessage(RootModel[Annotated[TraceEvent, Field(discriminator="event")]]):
    """Any message the server sends on the trace WebSocket."""


_EXPORTS: tuple[tuple[str, type[BaseModel], JsonSchemaMode], ...] = (
    ("traceEvent", TraceEventMessage, "serialization"),
    ("traceStart", TraceStartRequest, "validation"),
    ("auditRequest", AuditRequest, "validation"),
    ("auditResponse", AuditResponse, "serialization"),
    ("profileRequest", ProfileRequest, "validation"),
    ("profileResponse", ProfileResponse, "serialization"),
    ("health", HealthResponse, "serialization"),
)


def build_contract_schema() -> dict[str, Any]:
    keys, defs = models_json_schema(
        [(model, mode) for _, model, mode in _EXPORTS],
        ref_template="#/$defs/{model}",
    )
    properties = {name: keys[(model, mode)] for name, model, mode in _EXPORTS}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "TraceLabContracts",
        "description": f"TraceLab wire contracts, schema version {SCHEMA_VERSION}.",
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
        "$defs": dict(sorted(defs.get("$defs", {}).items())),
    }
