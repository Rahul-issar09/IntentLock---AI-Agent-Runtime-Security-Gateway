from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_liveness():
    assert client.get("/api/v1/health/live").json() == {"status": "ok"}


def test_readiness_unavailable_without_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_simulation_needs_no_provider_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert client.get("/api/v1/system/mode").json() == {"provider": "simulation", "delivery": "mock_outbox_only"}


def test_readiness_unavailable_when_postgres_cannot_be_reached(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://nobody:invalid@127.0.0.1:1/intentlock_test")
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
