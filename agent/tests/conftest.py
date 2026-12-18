import pytest
from fastapi.testclient import TestClient

from agent import main
from backend.main import app


@pytest.fixture
def api(tmp_path, monkeypatch) -> TestClient:
    """Point the agent at a backend seeded fresh in a temporary database."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    with TestClient(app) as client:
        return client
