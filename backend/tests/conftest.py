from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from backend import agent_service
from backend.main import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    """A client for a backend seeded fresh in a temporary database."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(agent_service, "resume", lambda _: None)
    with TestClient(app) as test_client:
        yield test_client
