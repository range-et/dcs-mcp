# SPDX-License-Identifier: GPL-3.0-or-later
import os
from pathlib import Path

import pytest
from hypothesis import settings

settings.register_profile("ci", max_examples=500, deadline=None, print_blob=True)
settings.register_profile("dev", max_examples=100, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _skip_remote_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOKER_SKIP_UPDATE_CHECK", "1")


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES
