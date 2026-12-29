"""The app as Lambda runs it: through the handler, with no startup hook."""

import json
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from backend import db, main
from backend.tests.sign_in import signed_in


def call(path, method="GET", **headers):
    """Send the handler the event a Function URL makes of a request."""
    address = {"method": method, "path": path, "sourceIp": "127.0.0.1"}
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "app.test", **headers},
        "requestContext": {"http": address, "domainName": "app.test"},
        "isBase64Encoded": False,
    }
    context: Any = None
    return main.handler(event, context)


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    """A stand-in for the dashboard's build."""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<title>UnderCover</title>")
    (folder / "assets" / "app.js").write_text("let app;")
    (tmp_path / "secret.txt").write_text("not for the browser")
    monkeypatch.setattr(main, "DASHBOARD", folder)


def test_health_needs_no_startup_and_no_database():
    answer = call("/api/health")
    assert (answer["statusCode"], json.loads(answer["body"])) == (200, {"status": "ok"})


@pytest.mark.usefixtures("client")
def test_a_handler_reads_the_claims():
    answer = call("/api/claims", authorization=signed_in()["Authorization"])
    assert (answer["statusCode"], len(json.loads(answer["body"]))) == (200, 26)


@pytest.mark.usefixtures("dashboard")
@pytest.mark.parametrize("path", ["/", "/scoreboard", "/apiary"])
def test_a_page_is_the_dashboard(path):
    answer = call(path)
    assert answer["statusCode"] == 200
    assert "<title>UnderCover</title>" in answer["body"]


@pytest.mark.usefixtures("dashboard")
def test_a_file_is_served_at_its_path_and_nothing_outside_the_build():
    assert call("/assets/app.js")["body"] == "let app;"
    assert "not for the browser" not in call("/../secret.txt")["body"]


@pytest.mark.usefixtures("dashboard")
@pytest.mark.parametrize("path", ["/api/unknown", "/api", "/api/"])
def test_an_unknown_api_path_is_a_404_in_json(path):
    answer = call(path)
    assert (answer["statusCode"], json.loads(answer["body"])) == (
        404,
        {"detail": "Not Found"},
    )


def test_with_no_build_there_is_no_page(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DASHBOARD", tmp_path / "missing")
    assert call("/")["statusCode"] == 404


def test_on_lambda_each_request_opens_a_connection_of_its_own(client, monkeypatch):
    made = []

    def engine(address, **settings):
        made.append((address, settings))
        return create_engine("sqlite://")

    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "undercover")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host:6543/postgres")
    monkeypatch.setattr(db, "create_engine", engine)
    db.engine_for.cache_clear()
    db.engine()
    db.engine_for.cache_clear()
    ((address, settings),) = made
    assert address == "postgresql+psycopg://user:pass@host:6543/postgres"
    assert settings["poolclass"] is NullPool
    assert settings["connect_args"]["prepare_threshold"] is None
    assert "search_path=undercover" in settings["connect_args"]["options"]
