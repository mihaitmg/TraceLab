from pathlib import Path

import pytest
from pydantic import ValidationError

from tracelab.config import Settings


def test_defaults_match_documented_budgets() -> None:
    s = Settings()
    assert s.max_steps == 5000
    assert s.session_timeout_sec == 60.0
    assert s.step_inactivity_timeout_sec == 3.0
    assert "-g3" in s.gcc_flags
    assert "-O0" in s.gcc_flags
    assert "-no-pie" in s.gcc_flags


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRACELAB_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("TRACELAB_MAX_STEPS", "42")
    s = Settings()
    assert s.workspace_root == tmp_path
    assert s.max_steps == 42


def test_journal_capacity_is_bounded_by_the_record_commit_width() -> None:
    with pytest.raises(ValidationError):
        Settings(alloc_journal_capacity=(1 << 24) + 1)
    assert Settings(alloc_journal_capacity=1 << 24).alloc_journal_capacity == 1 << 24
