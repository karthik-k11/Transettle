
from fastapi.testclient import TestClient

from transettle.api.main import app


def test_health_endpoint_returns_healthy_status():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "application": "Transettle",
        "environment": "development",
    }


def test_api_documentation_is_available():
    with TestClient(app) as client:
        response = client.get("/docs")

    assert response.status_code == 200