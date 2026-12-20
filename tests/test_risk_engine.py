import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from services.risk_engine import assess, classify, DEFAULT_WEIGHTS


def test_weights_match_spec():
    assert DEFAULT_WEIGHTS == {"temperature": 0.25, "wind": 0.20,
                               "precipitation": 0.25, "visibility": 0.30}


def test_mild_day_is_low():
    r = assess({"temperature_c": 12, "feels_like_c": 11, "wind_kmh": 8,
                "gust_kmh": 15, "precipitation_mm": 0, "snowfall_cm": 0,
                "visibility_m": 20000, "weather_code": 1})
    assert r["level"] == "Low" and r["score"] < 25 and not r["hazards"]
    assert r["data_completeness_pct"] == 100 and r["confidence"] == "high"


def test_blizzard_is_severe_and_explained():
    r = assess({"temperature_c": -14, "feels_like_c": -24, "wind_kmh": 55,
                "gust_kmh": 85, "precipitation_mm": 2.0, "snowfall_cm": 3.0,
                "visibility_m": 150, "weather_code": 75})
    assert r["level"] == "Severe" and r["score"] >= 75
    # Four weighted factors, contributions sum to the score.
    assert len(r["factors"]) == 4
    assert abs(sum(f["contribution"] for f in r["factors"]) - r["score"]) <= 1
    assert r["top_contributor"] in ("visibility", "precipitation", "temperature")
    assert any("snow" in h.lower() for h in r["hazards"])


def test_weighted_formula_exact():
    # Only visibility bad (dense fog): 100 x 0.30 = 30 -> Moderate.
    r = assess({"temperature_c": 15, "feels_like_c": 15, "wind_kmh": 0,
                "gust_kmh": 0, "precipitation_mm": 0, "snowfall_cm": 0,
                "visibility_m": 50, "weather_code": 45})
    assert r["score"] == 30 and r["level"] == "Moderate"
    assert r["top_contributor"] == "visibility"


def test_black_ice_recipe():
    r = assess({"temperature_c": 0, "feels_like_c": -1, "wind_kmh": 5,
                "precipitation_mm": 0.4, "humidity_pct": 92, "visibility_m": 8000,
                "weather_code": 61})
    assert any("black ice" in h.lower() for h in r["hazards"])


def test_missing_visibility_is_not_zero_risk():
    # Visibility missing: factor excluded, weights renormalised, flagged.
    r = assess({"temperature_c": -15, "feels_like_c": -22, "wind_kmh": 50,
                "gust_kmh": 70, "precipitation_mm": 3, "snowfall_cm": 2,
                "weather_code": 73})
    assert "visibility" in r["missing_factors"]
    assert r["data_completeness_pct"] == 70
    vis = next(f for f in r["factors"] if f["key"] == "visibility")
    assert vis["available"] is False and vis["score"] is None
    assert r["score"] >= 50  # renormalised, not diluted toward zero


def test_all_missing_is_unknown_not_low():
    r = assess({})
    assert r["score"] is None and r["level"] == "Unknown"
    assert classify(999) == "Unknown conditions"


def test_custom_weights():
    r = assess({"temperature_c": 15, "feels_like_c": 15, "wind_kmh": 0,
                "precipitation_mm": 0, "visibility_m": 50, "weather_code": 45},
               weights={"temperature": 0, "wind": 0, "precipitation": 0, "visibility": 1})
    assert r["score"] == 100
