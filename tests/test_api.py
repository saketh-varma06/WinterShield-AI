import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import pytest
from app import create_app
from services.store import LocalStore


@pytest.fixture()
def client(tmp_path):
    app = create_app(store=LocalStore(str(tmp_path / "test.db")))
    app.config["TESTING"] = True
    return app.test_client()


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json["status"] == "ok"


def test_weather_validation(client):
    assert client.get("/api/weather").status_code == 400
    assert client.get("/api/weather?lat=999&lon=0").status_code == 400


def test_report_lifecycle_and_privacy_rounding(client):
    r = client.post("/api/reports", json={
        "type": "ice", "severity": "high", "description": "Icy bridge",
        "place": "Test Bridge", "latitude": 52.52001, "longitude": 13.40499})
    assert r.status_code == 201
    body = r.json
    assert body["status"] == "unverified"
    assert body["latitude"] == 52.52  # rounded to ~1 km grid
    for _ in range(3):
        r = client.post(f"/api/reports/{body['id']}/confirm")
    assert r.json["status"] == "community-confirmed"
    assert len(client.get("/api/reports").json["reports"]) == 1


def test_report_validation(client):
    assert client.post("/api/reports", json={
        "type": "aliens", "latitude": 1, "longitude": 2}).status_code == 400


def test_checkin_overdue_logic(client):
    r = client.post("/api/checkins", json={"name": "Gran", "due_in_hours": 0.1})
    assert r.status_code == 201
    data = client.get("/api/checkins").json
    assert data["overdue_count"] == 0
    cid = data["checkins"][0]["id"]
    r = client.post(f"/api/checkins/{cid}/complete")
    assert r.json["status"] == "completed"


def test_copilot_without_context_does_not_invent_weather(client):
    r = client.post("/api/copilot", json={"message": "What is the temperature?"})
    assert r.status_code == 200
    assert "don't have live weather" in r.json["reply"]


def test_copilot_grounded_in_context(client):
    ctx = {"current": {"temperature_c": -5, "feels_like_c": -11},
           "risk": {"level": "High", "score": 62, "condition": "Snowfall",
                    "hazards": ["Snowfall / slippery surfaces"],
                    "factors": [{"factor": "Snowfall", "points": 14, "detail": "x"}],
                    "recommendations": ["Allow double journey time."]}}
    r = client.post("/api/copilot", json={"message": "Is it safe to drive?", "context": ctx})
    assert "High (62/100)" in r.json["reply"]
    assert r.json["checklist"]


def test_analytics_shape(client):
    r = client.get("/api/analytics")
    assert r.status_code == 200
    assert "reports_by_type" in r.json and "recent_assessments" in r.json


def test_spec_aliases_exist(client):
    assert client.get("/api/location?q=ab").status_code in (200, 502)
    assert client.get("/api/community/reports").status_code == 200
    assert client.get("/api/risk").status_code == 400  # validation
    assert client.get("/api/route").status_code == 400


def test_journey_analyze_with_mocked_upstreams(client, monkeypatch):
    import app as app_module
    places = {
        "Shimla": [{"name": "Shimla", "admin1": "Himachal Pradesh", "country": "India",
                    "latitude": 31.10, "longitude": 77.17}],
        "Manali": [{"name": "Manali", "admin1": "Himachal Pradesh", "country": "India",
                    "latitude": 32.24, "longitude": 77.19}],
    }
    monkeypatch.setattr(app_module.weather, "geocode", lambda q, count=5: places[q])
    monkeypatch.setattr(app_module.weather, "route", lambda o, d: {
        "distance_km": 243.4, "duration_min": 256,
        "geometry": [[31.10, 77.17], [32.24, 77.19]],
        "sample_points": [{"latitude": 31.10, "longitude": 77.17},
                          {"latitude": 32.24, "longitude": 77.19}],
        "source": "OSRM (mocked in test)"})
    from services import risk_engine
    def fake_multi(points):
        out = []
        for i, _ in enumerate(points):
            obs = {"temperature_c": -2 - i * 4, "feels_like_c": -6 - i * 5,
                   "wind_kmh": 20, "gust_kmh": 35, "precipitation_mm": 0.5,
                   "rainfall_mm": 0, "snowfall_cm": 0.4 + i * 1.2, "visibility_m": 800 - i * 550,
                   "weather_code": 71, "humidity_pct": 90}
            out.append({"current": obs, "risk": risk_engine.assess(obs),
                        "observed_at": "2026-12-18T10:00",
                        "forecast_plus_3h": {"time": "2026-12-18T13:00",
                                             "temperature_c": obs["temperature_c"],
                                             "condition": "Light snowfall",
                                             "risk_score": 40, "risk_level": "Moderate"}})
        return out
    monkeypatch.setattr(app_module.weather, "fetch_current_multi", fake_multi)
    r = client.post("/api/journey/analyze", json={"origin": "Shimla", "destination": "Manali"})
    assert r.status_code == 200
    body = r.json
    assert body["distance_km"] == 243.4
    assert body["highest_risk_segment"]["label"].startswith("Destination")
    assert body["departure_comparison"]["trend"] in ("improving", "worsening", "broadly stable")
    assert body["saved_journey_id"]
    assert "no traffic" in body["note"]


def test_weather_service_parsing_with_mocked_http(monkeypatch):
    from services import weather as weather_service
    payload = {
        "latitude": 31.1, "longitude": 77.17, "timezone": "Asia/Kolkata", "elevation": 2200,
        "current": {"time": "2026-12-18T10:00", "temperature_2m": 2.0,
                    "relative_humidity_2m": 80, "apparent_temperature": -1.0,
                    "precipitation": 0.4, "rain": 0.1, "snowfall": 0.3,
                    "weather_code": 71, "wind_speed_10m": 18, "wind_gusts_10m": 32},
        "hourly": {"time": [f"2026-12-18T{h:02d}:00" for h in range(24)],
                   "temperature_2m": [2.0] * 24, "apparent_temperature": [-1.0] * 24,
                   "precipitation_probability": [60] * 24, "precipitation": [0.4] * 24,
                   "snowfall": [0.3] * 24, "weather_code": [71] * 24,
                   "wind_speed_10m": [18] * 24, "wind_gusts_10m": [32] * 24,
                   "visibility": [3000] * 24},
        "daily": {"time": ["2026-12-18"], "weather_code": [71],
                  "temperature_2m_max": [5], "temperature_2m_min": [-2],
                  "sunrise": ["2026-12-18T07:00"], "sunset": ["2026-12-18T17:30"],
                  "precipitation_sum": [4], "snowfall_sum": [3],
                  "wind_speed_10m_max": [40]},
    }
    monkeypatch.setattr(weather_service, "_get", lambda url, params, timeout=12: payload)
    weather_service._cache.clear()
    w = weather_service.fetch_weather(31.1, 77.17)
    assert w["current"]["rainfall_mm"] == 0.1
    assert w["current"]["visibility_m"] == 3000
    assert w["risk"]["score"] is not None and len(w["hourly_24h"]) == 14
