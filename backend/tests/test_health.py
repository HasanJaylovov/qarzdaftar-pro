from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_versioned_health_endpoint():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["version"] == "v1"


class FakeConnection:
    def __init__(self, should_fail: bool = False):
        self.should_fail = should_fail

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def execute(self, statement):
        if self.should_fail:
            raise RuntimeError("simulated database outage")
        assert str(statement) == "SELECT 1"


class FakeEngine:
    def __init__(self, should_fail: bool = False):
        self.should_fail = should_fail

    def connect(self):
        return FakeConnection(self.should_fail)


def test_readiness_endpoint_checks_database(monkeypatch):
    import app.main

    monkeypatch.setattr(app.main, "engine", FakeEngine())
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "connected"}


def test_readiness_endpoint_returns_503_when_database_unavailable(monkeypatch):
    import app.main

    monkeypatch.setattr(app.main, "engine", FakeEngine(should_fail=True))
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == "database unavailable"
