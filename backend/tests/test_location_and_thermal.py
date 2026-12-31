"""Tests for reverse geocoding, batched thermal grid, and OpenMeteoClient list support."""

import logging

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.api.chat import get_openmeteo_client
from app.config import Settings, get_settings
from app.main import create_app
from app.services.forecast import FORECAST_API_URL
from app.services.geocoding import NOMINATIM_REVERSE_URL, _reverse_cache
from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError


def _make_test_client() -> TestClient:
    settings = Settings(groq_api_key="", app_env="test")
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_openmeteo_client] = lambda: OpenMeteoClient(
        cache_ttl_seconds=0,
        max_retries=0,
    )
    return TestClient(app)


@pytest.mark.asyncio
@respx.mock
async def test_openmeteo_client_single_rejects_list_while_batch_accepts_list() -> None:
    """Single-point get_json still rejects list payloads; get_json_batch accepts them."""
    url = "https://api.open-meteo.com/v1/forecast"
    respx.get(url).mock(
        return_value=httpx.Response(
            200,
            json=[{"latitude": 18.5, "current": {"temperature_2m": 27.1}}],
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0, max_retries=0)

    with pytest.raises(OpenMeteoError, match="non-object"):
        await client.get_json(url, {"latitude": 18.5, "longitude": 73.8})

    batch = await client.get_json_batch(url, {"latitude": "18.5,19.0", "longitude": "73.8,72.8"})
    assert isinstance(batch, list)
    assert len(batch) == 1
    assert batch[0]["current"]["temperature_2m"] == 27.1


@pytest.mark.asyncio
@respx.mock
async def test_reverse_geocode_success_and_cache_and_user_agent() -> None:
    """GET /api/geocode/reverse sends User-Agent, returns place name, and caches results."""
    await _reverse_cache.clear()
    route = respx.get(NOMINATIM_REVERSE_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "display_name": "Kothrud, Pune, Maharashtra, India",
                "address": {
                    "suburb": "Kothrud",
                    "city": "Pune",
                    "state": "Maharashtra",
                    "country": "India",
                },
            },
        )
    )

    client = _make_test_client()
    resp1 = client.get("/api/geocode/reverse", params={"lat": 18.5074, "lon": 73.8077})
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1["found"] is True
    assert data1["name"] == "Pune"
    assert data1["state"] == "Maharashtra"
    assert data1["source"] == "Nominatim"
    assert route.call_count == 1
    assert "Vayu-Vaani" in route.calls[0].request.headers.get("User-Agent", "")

    # Second call with same coordinates should hit cache and not call Nominatim again.
    resp2 = client.get("/api/geocode/reverse", params={"lat": 18.5074, "lon": 73.8077})
    assert resp2.status_code == 200
    assert resp2.json()["name"] == "Pune"
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_reverse_geocode_failure_returns_502_without_logging_coords(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Reverse geocoding failure returns 502 and does not log GPS coordinates."""
    await _reverse_cache.clear()
    respx.get(NOMINATIM_REVERSE_URL).mock(return_value=httpx.Response(503))

    client = _make_test_client()
    with caplog.at_level(logging.DEBUG):
        resp = client.get("/api/geocode/reverse", params={"lat": 12.9716, "lon": 77.5946})

    assert resp.status_code == 502
    app_logs = "\n".join(
        record.getMessage() for record in caplog.records if record.name.startswith("vayu_vaani")
    )
    assert "12.9716" not in app_logs
    assert "77.5946" not in app_logs


@respx.mock
def test_thermal_grid_batched_request_and_missing_data() -> None:
    """GET /api/thermal-grid batches Open-Meteo in one call and preserves missing points."""

    def _mock_batch(request: httpx.Request) -> httpx.Response:
        lats = request.url.params["latitude"].split(",")
        lons = request.url.params["longitude"].split(",")
        assert len(lats) == 4
        assert len(lons) == 4
        items = []
        for idx, (lat, lon) in enumerate(zip(lats, lons, strict=True)):
            temp = None if idx == 2 else 25.0 + idx
            items.append(
                {
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "current": {"time": "2026-12-31T14:00", "temperature_2m": temp},
                }
            )
        return httpx.Response(200, json=items)

    route = respx.get(FORECAST_API_URL).mock(side_effect=_mock_batch)
    client = _make_test_client()

    resp = client.get(
        "/api/thermal-grid",
        params={"south": 18.0, "west": 73.0, "north": 19.0, "east": 74.0, "rows": 2, "cols": 2},
    )
    assert resp.status_code == 200
    assert route.call_count == 1
    data = resp.json()
    assert data["rows"] == 2
    assert data["cols"] == 2
    assert data["data_time"] == "2026-12-31T14:00"
    assert len(data["points"]) == 4
    assert data["points"][0]["temperature_c"] == 25.0
    assert data["points"][2]["temperature_c"] is None


def test_thermal_grid_rejects_oversized_or_invalid_bounds() -> None:
    """GET /api/thermal-grid rejects invalid bounds and oversized grids."""
    client = _make_test_client()
    bad_size = client.get(
        "/api/thermal-grid",
        params={"south": 18.0, "west": 73.0, "north": 19.0, "east": 74.0, "rows": 7, "cols": 7},
    )
    assert bad_size.status_code == 422

    bad_bounds = client.get(
        "/api/thermal-grid",
        params={"south": 20.0, "west": 73.0, "north": 19.0, "east": 74.0, "rows": 2, "cols": 2},
    )
    assert bad_bounds.status_code == 422
