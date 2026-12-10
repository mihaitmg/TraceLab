"""The address-space limit the traced program really runs under."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.sandbox.limits import inferior_address_space_bytes


@pytest.fixture
def settings() -> Settings:
    return Settings(workspace_root=Path("/nonexistent"))


def test_inferior_runs_under_its_own_limit_with_prlimit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tracelab.sandbox.limits.shutil.which", lambda name: f"/usr/bin/{name}")
    assert inferior_address_space_bytes(settings) == settings.inferior_address_space_bytes


def test_inferior_inherits_the_debugger_limit_without_prlimit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tracelab.sandbox.limits.shutil.which", lambda _name: None)
    assert inferior_address_space_bytes(settings) == settings.debugger_address_space_bytes
