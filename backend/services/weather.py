"""Live weather via Open-Meteo (free, no API key, real model data).
Geocoding via Open-Meteo Geocoding; routing via OSRM public router.
All results carry source + fetch time. Nothing is fabricated: on upstream
failure we raise WeatherUnavailable and the API returns a clear 502.
"""
from __future__ import annotations
import time
from datetime import datetime, timezone

import requests

from . import risk_engine

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
SOURCE = "Open-Meteo (live forecast model data)"
_cache: dict = {}
CACHE_TTL = 600  # seconds


class WeatherUnavailable(Exception):
    pass


def _get(url, params, timeout=12):
    try:
        r = requests.get(url, params=params, timeout=timeout,
                         headers={"User-Agent": "WinterShieldAI/1.0 (Winter Hacks 2026)"})
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        raise WeatherUnavailable(f"Upstream weather service unavailable: {e}") from e


def geocode(query: str, count: int = 5):
    data = _get(GEOCODE_URL, {"name": query, "count": count, "language": "en", "format": "json"})
    return [{
        "name": r.get("name"), "country": r.get("country"), "admin1": r.get("admin1"),
        "latitude": r["latitude"], "longitude": r["longitude"], "timezone": r.get("timezone"),
    } for r in data.get("results", [])]


def fetch_weather(lat: float, lon: float, force: bool = False) -> dict:
    key = (round(lat, 3), round(lon, 3))
    hit = _cache.get(key)
    if hit and not force and time.time() - hit[0] < CACHE_TTL:
        return hit[1]

    try:
        return _fetch_open_meteo(lat, lon, key)
    except WeatherUnavailable:
        result = _fetch_metno(lat, lon)  # live fallback, labelled in source
        _cache[key] = (time.time(), result)
        return result


def _fetch_open_meteo(lat, lon, key):
    data = _get(FORECAST_URL, {
        "latitude": lat, "longitude": lon, "timezone": "auto",
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,rain,"
                   "snowfall,weather_code,wind_speed_10m,wind_gusts_10m",
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,"
                  "snowfall,weather_code,wind_speed_10m,wind_gusts_10m,visibility",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,"
                 "precipitation_sum,snowfall_sum,wind_speed_10m_max",
        "forecast_days": 7,
    })
    cur, hourly, daily = data["current"], data["hourly"], data["daily"]

    # Visibility is hourly-only in Open-Meteo: take the current hour's value.
    vis = None
    if cur["time"][:13] in [t[:13] for t in hourly["time"]]:
        idx = [t[:13] for t in hourly["time"]].index(cur["time"][:13])
        vis = hourly["visibility"][idx]

    obs = {
        "temperature_c": cur.get("temperature_2m"),
        "feels_like_c": cur.get("apparent_temperature"),
        "humidity_pct": cur.get("relative_humidity_2m"),
        "wind_kmh": cur.get("wind_speed_10m"),
        "gust_kmh": cur.get("wind_gusts_10m"),
        "precipitation_mm": cur.get("precipitation"),
        "rainfall_mm": cur.get("rain"),
        "snowfall_cm": cur.get("snowfall"),
        "visibility_m": vis,
        "weather_code": cur.get("weather_code"),
    }
    # Next 24 hours, each with its own risk score for the trend chart.
    start = next((i for i, t in enumerate(hourly["time"]) if t >= cur["time"]), 0)
    hours = []
    for i in range(start, min(start + 24, len(hourly["time"]))):
        h_obs = {
            "temperature_c": hourly["temperature_2m"][i],
            "feels_like_c": hourly["apparent_temperature"][i],
            "wind_kmh": hourly["wind_speed_10m"][i],
            "gust_kmh": hourly["wind_gusts_10m"][i],
            "precipitation_mm": hourly["precipitation"][i],
            "snowfall_cm": hourly["snowfall"][i],
            "visibility_m": hourly["visibility"][i],
            "weather_code": hourly["weather_code"][i],
        }
        r = risk_engine.assess(h_obs)
        hours.append({"time": hourly["time"][i], **h_obs,
                      "precipitation_probability": hourly["precipitation_probability"][i],
                      "risk_score": r["score"], "risk_level": r["level"],
                      "icon": risk_engine.icon(h_obs["weather_code"]), "condition": r["condition"]})

    result = {
        "location": {"latitude": data["latitude"], "longitude": data["longitude"],
                     "timezone": data.get("timezone"), "elevation_m": data.get("elevation")},
        "observed_at": cur["time"],
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "source": SOURCE,
        "current": obs,
        "risk": risk_engine.assess(obs),
        "hourly_24h": hours,
        "daily": [{
            "date": daily["time"][i], "weather_code": daily["weather_code"][i],
            "condition": risk_engine.classify(daily["weather_code"][i]),
            "icon": risk_engine.icon(daily["weather_code"][i]),
            "temp_max_c": daily["temperature_2m_max"][i],
            "temp_min_c": daily["temperature_2m_min"][i],
            "precipitation_mm": daily["precipitation_sum"][i],
            "snowfall_cm": daily["snowfall_sum"][i],
            "wind_max_kmh": daily["wind_speed_10m_max"][i],
            "sunrise": daily["sunrise"][i], "sunset": daily["sunset"][i],
        } for i in range(len(daily["time"]))],
    }
    _cache[key] = (time.time(), result)
    return result


def fetch_current_multi(points):
    """Current conditions for several points in ONE Open-Meteo request
    (comma-separated coordinates) — avoids rate-limit bursts on journeys."""
    try:
        return _fetch_multi_open_meteo(points)
    except WeatherUnavailable:
        out = []
        for p in points:
            w = _fetch_metno(p["latitude"], p["longitude"])
            later = w["hourly_24h"][min(3, len(w["hourly_24h"]) - 1)]
            out.append({"current": w["current"], "risk": w["risk"],
                        "observed_at": w["observed_at"],
                        "forecast_plus_3h": {"time": later["time"],
                                             "temperature_c": later["temperature_c"],
                                             "condition": later["condition"],
                                             "risk_score": later["risk_score"],
                                             "risk_level": later["risk_level"]}})
        return out


def _fetch_multi_open_meteo(points):
    data = _get(FORECAST_URL, {
        "latitude": ",".join(str(p["latitude"]) for p in points),
        "longitude": ",".join(str(p["longitude"]) for p in points),
        "timezone": "auto",
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,rain,"
                   "snowfall,weather_code,wind_speed_10m,wind_gusts_10m",
        "hourly": "temperature_2m,apparent_temperature,precipitation,rain,snowfall,"
                  "weather_code,wind_speed_10m,wind_gusts_10m,visibility,relative_humidity_2m",
        "forecast_days": 2,
    })
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        cur, hourly = d["current"], d["hourly"]
        hours = [t[:13] for t in hourly["time"]]
        idx = hours.index(cur["time"][:13]) if cur["time"][:13] in hours else 0
        obs = {
            "temperature_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "gust_kmh": cur.get("wind_gusts_10m"),
            "precipitation_mm": cur.get("precipitation"),
            "rainfall_mm": cur.get("rain"),
            "snowfall_cm": cur.get("snowfall"),
            "visibility_m": hourly["visibility"][idx],
            "weather_code": cur.get("weather_code"),
        }
        # Near-term (+3h) forecast risk for departure-time comparison.
        j = min(idx + 3, len(hourly["time"]) - 1)
        later_obs = {
            "temperature_c": hourly["temperature_2m"][j],
            "feels_like_c": hourly["apparent_temperature"][j],
            "humidity_pct": hourly["relative_humidity_2m"][j],
            "wind_kmh": hourly["wind_speed_10m"][j],
            "gust_kmh": hourly["wind_gusts_10m"][j],
            "precipitation_mm": hourly["precipitation"][j],
            "rainfall_mm": hourly["rain"][j],
            "snowfall_cm": hourly["snowfall"][j],
            "visibility_m": hourly["visibility"][j],
            "weather_code": hourly["weather_code"][j],
        }
        later_risk = risk_engine.assess(later_obs)
        out.append({"current": obs, "risk": risk_engine.assess(obs),
                    "observed_at": cur["time"],
                    "forecast_plus_3h": {"time": hourly["time"][j],
                                         "temperature_c": later_obs["temperature_c"],
                                         "condition": later_risk["condition"],
                                         "risk_score": later_risk["score"],
                                         "risk_level": later_risk["level"]}})
    return out


def route(origin: dict, destination: dict) -> dict:
    """Real driving route from OSRM; sampled points for weather comparison."""
    url = (f"{OSRM_URL}/{origin['longitude']},{origin['latitude']};"
           f"{destination['longitude']},{destination['latitude']}")
    data = _get(url, {"overview": "full", "geometries": "geojson"}, timeout=15)
    if data.get("code") != "Ok" or not data.get("routes"):
        raise WeatherUnavailable("No driving route found between those places.")
    r = data["routes"][0]
    coords = r["geometry"]["coordinates"]  # [lon, lat]
    n = len(coords)
    sample_idx = sorted({0, n // 4, n // 2, 3 * n // 4, n - 1}) if n > 4 else list(range(n))
    return {
        "distance_km": round(r["distance"] / 1000, 1),
        "duration_min": round(r["duration"] / 60),
        "geometry": [[c[1], c[0]] for c in coords],  # [lat, lon] for Leaflet
        "sample_points": [{"latitude": coords[i][1], "longitude": coords[i][0]} for i in sample_idx],
        "source": "OSRM (OpenStreetMap road network)",
    }


# ---------------- Fallback provider: MET Norway ----------------
# Used ONLY when Open-Meteo is unavailable/rate-limited. Still live data,
# clearly labelled in `source`. Visibility is not provided by MET Norway
# compact, so that factor is honestly excluded by the risk engine.
METNO_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
_SYMBOL_CODE = [
    ("thunder", 95), ("heavysnow", 75), ("snow", 73), ("sleet", 66),
    ("heavyrain", 65), ("rain", 63), ("fog", 45), ("cloudy", 3),
    ("partlycloudy", 2), ("fair", 1), ("clearsky", 0),
]


def _symbol_to_code(symbol):
    s = (symbol or "").lower()
    for key, code in _SYMBOL_CODE:
        if key in s:
            return code
    return 3


def _wind_chill(temp_c, wind_kmh):
    if temp_c is None or wind_kmh is None or temp_c > 10 or wind_kmh <= 4.8:
        return temp_c
    v = wind_kmh ** 0.16
    return round(13.12 + 0.6215 * temp_c - 11.37 * v + 0.3965 * temp_c * v, 1)


def _metno_obs(entry):
    inst = entry["data"]["instant"]["details"]
    nxt = entry["data"].get("next_1_hours", {})
    precip = nxt.get("details", {}).get("precipitation_amount")
    code = _symbol_to_code(nxt.get("summary", {}).get("symbol_code"))
    temp = inst.get("air_temperature")
    wind_kmh = round(inst["wind_speed"] * 3.6, 1) if inst.get("wind_speed") is not None else None
    is_snow = code in (71, 73, 75, 85, 86)
    return {
        "temperature_c": temp,
        "feels_like_c": _wind_chill(temp, wind_kmh),
        "humidity_pct": inst.get("relative_humidity"),
        "wind_kmh": wind_kmh, "gust_kmh": None,
        "precipitation_mm": precip,
        "rainfall_mm": None if is_snow else precip,
        # Approx 10:1 snow ratio when MET Norway reports snow.
        "snowfall_cm": precip if is_snow else 0,
        "visibility_m": None,
        "weather_code": code,
    }


def _fetch_metno(lat, lon):
    data = _get(METNO_URL, {"lat": round(lat, 4), "lon": round(lon, 4)})
    series = data["properties"]["timeseries"]
    if not series:
        raise WeatherUnavailable("MET Norway returned no forecast")
    obs = _metno_obs(series[0])
    hours = []
    for entry in series[:24]:
        h_obs = _metno_obs(entry)
        r = risk_engine.assess(h_obs)
        hours.append({"time": entry["time"][:16], **h_obs,
                      "precipitation_probability": None,
                      "risk_score": r["score"], "risk_level": r["level"],
                      "icon": r["icon"], "condition": r["condition"]})
    from collections import defaultdict
    by_day = defaultdict(list)
    for entry in series:
        by_day[entry["time"][:10]].append(entry)
    daily = []
    for date in sorted(by_day)[:7]:
        entries = by_day[date]
        temps = [e["data"]["instant"]["details"]["air_temperature"] for e in entries]
        precips = [e["data"].get("next_1_hours", {}).get("details", {})
                   .get("precipitation_amount") or 0 for e in entries]
        mid = entries[len(entries) // 2]
        code = _metno_obs(mid)["weather_code"]
        daily.append({"date": date, "weather_code": code,
                      "condition": risk_engine.classify(code),
                      "icon": risk_engine.icon(code),
                      "temp_max_c": max(temps), "temp_min_c": min(temps),
                      "precipitation_mm": round(sum(precips), 1),
                      "snowfall_cm": None, "wind_max_kmh": None,
                      "sunrise": None, "sunset": None})
    return {
        "location": {"latitude": lat, "longitude": lon, "timezone": "UTC",
                     "elevation_m": None},
        "observed_at": series[0]["time"][:16],
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "source": "MET Norway (live fallback — Open-Meteo unavailable; "
                  "visibility not provided, factor excluded)",
        "current": obs, "risk": risk_engine.assess(obs),
        "hourly_24h": hours, "daily": daily,
    }
