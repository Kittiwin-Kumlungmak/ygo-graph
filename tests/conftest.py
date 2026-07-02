import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_cards() -> list[dict]:
    """The 5-card sample 'data' list."""
    return json.loads((FIXTURES / "cards_sample.json").read_text())["data"]


@pytest.fixture
def checkdbver_payload() -> list[dict]:
    return json.loads((FIXTURES / "checkdbver.json").read_text())


@pytest.fixture
def db_path(tmp_path) -> str:
    return str(tmp_path / "test.sqlite")
