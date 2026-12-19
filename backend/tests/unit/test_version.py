"""The release version is written by hand in three places; they must never disagree."""

import json
import tomllib
from pathlib import Path

import pytest

from tracelab import __version__

BACKEND_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_PACKAGE = BACKEND_ROOT.parent / "frontend" / "package.json"


def test_package_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((BACKEND_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert __version__ == pyproject["project"]["version"]


def test_package_version_matches_frontend_package() -> None:
    # The Docker test stage copies the backend alone; the checkout always has both.
    if not FRONTEND_PACKAGE.is_file():
        pytest.skip("frontend/package.json is not part of this tree")
    package = json.loads(FRONTEND_PACKAGE.read_text(encoding="utf-8"))
    assert __version__ == package["version"]
