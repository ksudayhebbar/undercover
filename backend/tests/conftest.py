from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from backend import agent_service
from backend.main import app
from backend.tests.sign_in import AGENT, signed_in, trust
from backend.tests.stub_judge import stub_judge


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    """A client for a backend seeded fresh in a temporary database, with Dana Whitfield
    signed in and the agent's key."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    trust(monkeypatch)
    # Nothing listens here, so no test reaches a real agent
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:9")
    monkeypatch.delenv("UNDERCOVER_AGENT_RUNTIME", raising=False)
    stub_judge(monkeypatch)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    with TestClient(app, headers={**signed_in(), **AGENT}) as test_client:
        yield test_client


@pytest.fixture
def taken(monkeypatch) -> list[dict]:
    """An agent that takes everything it is asked for, and what that was."""
    asked = []
    monkeypatch.setattr(
        agent_service,
        "ask",
        lambda operation, **inputs: asked.append({"operation": operation, **inputs}),
    )
    return asked
