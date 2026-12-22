"""Tests for the health endpoint and application configuration."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_endpoint_returns_ok() -> None:
    """GET /api/health returns 200 with expected metadata and no secrets."""
    settings = Settings(gemini_api_key="", gemini_model="gemini-3.8-flash", app_env="test")
    app = create_app(settings=settings)
    # Override cached dependency so test settings are used
    from app.config import get_settings

    app.dependency_overrides[get_settings] = lambda: settings

    client = TestClient(app)
    response = client.get("/api/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app_name"] == "Vayu-Vaani"
    assert data["environment"] == "test"
    assert data["model"] == "gemini-3.8-flash"
    assert data["gemini_configured"] is False
    assert "timestamp" in data


def test_settings_parses_cors_origins() -> None:
    """CORS origins string is parsed into a clean list."""
    settings = Settings(cors_origins="http://localhost:5173, https://example.com ")
    assert settings.cors_origins_list == ["http://localhost:5173", "https://example.com"]
