from __future__ import annotations

import pytest

from .fake_gdb import FakeGdb, make_fake_gdb


@pytest.fixture
def fake_gdb() -> FakeGdb:
    return make_fake_gdb()
