"""
Smoke tests for ExamAI backend.

These tests use the in-process TestClient so they do not require a running
server or real external services.  They cover:
  - Module/config imports
  - GET /health  →  200, success=True
  - GET /health/dependencies  →  200 when the database answers, else 503
"""
import pytest

from app.db.session import get_db
from app.main import app


# ── Import smoke tests ────────────────────────────────────────────────────────

def test_app_imports():
    from app.main import app
    assert app.title == "ExamAI API"


def test_config_loading():
    from app.config import settings
    assert settings.APP_ENV in ["local", "staging", "production", "test"]


# ── HTTP route smoke tests ────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def client():
    # httpx.TestClient (via starlette) — in-process, no network.
    from fastapi.testclient import TestClient
    from app.main import app as _app
    with TestClient(_app, raise_server_exceptions=False) as c:
        yield c


class TestHealthEndpoint:
    def test_health_returns_200(self, client):
        r = client.get("/health")
        assert r.status_code == 200

    def test_health_success_true(self, client):
        body = client.get("/health").json()
        assert body["success"] is True
        assert body["error"] is None

    def test_health_has_status_field(self, client):
        body = client.get("/health").json()
        assert body["data"]["status"] == "healthy"

    def test_health_has_request_id_header(self, client):
        r = client.get("/health")
        assert "x-request-id" in r.headers

    def test_health_data_has_environment(self, client):
        body = client.get("/health").json()
        assert "environment" in body["data"]


class TestHealthDependenciesEndpoint:
    def test_reports_an_unreachable_database(self, client):
        class DeadSession:
            def execute(self, *_):
                raise ConnectionError("db.internal refused")

        app.dependency_overrides[get_db] = lambda: DeadSession()
        try:
            r = client.get("/health/dependencies")
        finally:
            app.dependency_overrides.pop(get_db)
        assert r.status_code == 503
        error = r.json()["error"]
        assert error["code"] == "DEPENDENCY_UNAVAILABLE"
        assert error["request_id"] == r.headers["x-request-id"]
        assert "internal" not in r.text

    def test_reports_a_reachable_database(self, ctx):
        client, _ = ctx
        r = client.get("/health/dependencies")
        assert (r.status_code, r.json()["data"]["status"]) == (200, "healthy")

    def test_has_request_id_header(self, client):
        r = client.get("/health/dependencies")
        assert "x-request-id" in r.headers


