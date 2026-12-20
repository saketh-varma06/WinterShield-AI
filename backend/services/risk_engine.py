"""Explainable, deterministic winter risk engine (pure Python, no LLM).

Weighted model (prototype engineering thresholds — NOT officially validated
meteorological or medical warning thresholds):

    Risk = Temperature×0.25 + Wind×0.20 + Precipitation×0.25 + Visibility×0.30

Each factor is normalised to 0-100 from the actual observed value via
piecewise-linear curves. Weights/thresholds are configurable. Missing
variables are NEVER silently treated as zero risk: the factor is marked
unavailable, remaining weights are renormalised, and data completeness /
confidence are reported alongside the score.
"""
from __future__ import annotations
import json
import os

WEATHER_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
    56: "Light freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Light freezing rain", 67: "Freezing rain",
    71: "Light snowfall", 73: "Snowfall", 75: "Heavy snowfall", 77: "Snow grains",
    80: "Light rain showers", 81: "Rain showers", 82: "Violent rain showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with heavy hail",
}
ICONS = {0: "☀️", 1: "🌤️", 2: "⛅", 3: "☁️", 45: "🌫️", 48: "🌫️",
         51: "🌦️", 53: "🌦️", 55: "🌧️", 56: "🧊", 57: "🧊", 61: "🌧️", 63: "🌧️",
         65: "🌧️", 66: "🧊", 67: "🧊", 71: "🌨️", 73: "❄️", 75: "❄️", 77: "🌨️",
         80: "🌦️", 81: "🌧️", 82: "⛈️", 85: "🌨️", 86: "❄️", 95: "⛈️", 96: "⛈️", 99: "⛈️"}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
FREEZING_RAIN_CODES = {56, 57, 66, 67}
FOG_CODES = {45, 48}

DEFAULT_WEIGHTS = {"temperature": 0.25, "wind": 0.20,
                   "precipitation": 0.25, "visibility": 0.30}
LEVELS = [(75, "Severe"), (50, "High"), (25, "Moderate"), (0, "Low")]


def configured_weights():
    raw = os.getenv("RISK_WEIGHTS")
    if raw:
        try:
            w = {k: float(v) for k, v in json.loads(raw).items()
                 if k in DEFAULT_WEIGHTS and float(v) >= 0}
            if w and sum(w.values()) > 0:
                return {**DEFAULT_WEIGHTS, **w}
        except (ValueError, TypeError):
            pass
    return dict(DEFAULT_WEIGHTS)


def classify(code):
    return WEATHER_CODES.get(code, "Unknown conditions")


def icon(code):
    return ICONS.get(code, "🌡️")


def _interp(value, points):
    """Piecewise-linear score. points: [(input, score)] sorted by input."""
    if value <= points[0][0]:
        return float(points[0][1])
    if value >= points[-1][0]:
        return float(points[-1][1])
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= value <= x1:
            return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
    return float(points[-1][1])


def _temperature_factor(obs):
    temp, feels = obs.get("temperature_c"), obs.get("feels_like_c")
    effective = feels if feels is not None else temp
    if effective is None:
        return None, "temperature unavailable"
    score = _interp(effective, [(-30, 100), (-20, 95), (-10, 80), (-5, 65),
                                (0, 50), (3, 30), (7, 12), (10, 0)])
    detail = f"Feels like {effective:.0f}°C"
    if temp is not None and feels is not None and abs(temp - feels) >= 3:
        detail += f" (actual {temp:.0f}°C — wind chill is significant)"
    if effective <= -10:
        detail += " — frostbite risk on exposed skin"
    elif effective <= 0:
        detail += " — below freezing"
    return score, detail


def _wind_factor(obs):
    wind, gust = obs.get("wind_kmh"), obs.get("gust_kmh")
    if wind is None and gust is None:
        return None, "wind unavailable"
    effective = max(wind or 0, (gust or 0) * 0.8)
    score = _interp(effective, [(0, 0), (15, 10), (25, 30), (40, 55),
                                (55, 75), (75, 95), (90, 100)])
    return score, f"Wind {wind or 0:.0f} km/h, gusts {gust or 0:.0f} km/h"


def _precipitation_factor(obs):
    precip, snow, code = obs.get("precipitation_mm"), obs.get("snowfall_cm"), obs.get("weather_code")
    if precip is None and snow is None and code is None:
        return None, "precipitation unavailable"
    score, notes = 0.0, []
    if precip is not None:
        score = max(score, _interp(precip, [(0, 0), (0.2, 15), (1, 35),
                                            (2.5, 55), (5, 75), (10, 95)]))
        if precip > 0:
            notes.append(f"{precip:.1f} mm/h precipitation")
    if snow:
        score = max(score, _interp(snow, [(0, 0), (0.2, 35), (1, 60), (2, 82), (4, 100)]))
        notes.append(f"{snow:.1f} cm/h snowfall")
    if code in FREEZING_RAIN_CODES:
        score = max(score, 88)
        notes.append("freezing rain — clear ice coating")
    elif code in SNOW_CODES:
        score = max(score, 45)
        notes.append("snowfall reported")
    # Black-ice recipe: near-freezing + moisture.
    temp, humidity = obs.get("temperature_c"), obs.get("humidity_pct")
    if temp is not None and -3 <= temp <= 1 and ((precip or 0) > 0 or (humidity or 0) >= 85):
        score = max(score, 70)
        notes.append(f"black-ice conditions ({temp:.0f}°C + moisture)")
    return score, "; ".join(notes) or "no precipitation"


def _visibility_factor(obs):
    vis, code = obs.get("visibility_m"), obs.get("weather_code")
    if vis is None:
        if code in FOG_CODES:
            return 70.0, "fog reported by model (no visibility value — estimated factor)"
        return None, "visibility unavailable"
    score = _interp(vis, [(50, 100), (200, 92), (500, 80), (1000, 65),
                          (2000, 45), (4000, 25), (6000, 10), (10000, 0)])
    label = "dense fog" if vis < 200 else "fog" if vis < 1000 else \
            "reduced visibility" if vis < 4000 else "good visibility"
    return score, f"Visibility {vis:.0f} m — {label}"


FACTOR_FUNCS = {"temperature": _temperature_factor, "wind": _wind_factor,
                "precipitation": _precipitation_factor, "visibility": _visibility_factor}
FACTOR_INPUTS = {
    "temperature": lambda o: {"temperature_c": o.get("temperature_c"),
                              "feels_like_c": o.get("feels_like_c")},
    "wind": lambda o: {"wind_kmh": o.get("wind_kmh"), "gust_kmh": o.get("gust_kmh")},
    "precipitation": lambda o: {"precipitation_mm": o.get("precipitation_mm"),
                                "snowfall_cm": o.get("snowfall_cm"),
                                "weather_code": o.get("weather_code")},
    "visibility": lambda o: {"visibility_m": o.get("visibility_m")},
}


def level_for(score):
    if score is None:
        return "Unknown"
    return next(name for threshold, name in LEVELS if score >= threshold)


def assess(obs: dict, weights: dict | None = None) -> dict:
    weights = weights or configured_weights()
    raw = {}
    for key, func in FACTOR_FUNCS.items():
        score, detail = func(obs)
        raw[key] = (score, detail)

    available_weight = sum(weights[k] for k, (s, _) in raw.items() if s is not None)
    factors, missing = [], []
    total = 0.0
    for key, (score, detail) in raw.items():
        if score is None:
            missing.append(key)
            factors.append({"key": key, "factor": key.title(), "available": False,
                            "score": None, "weight": weights[key],
                            "effective_weight": 0, "contribution": None, "points": 0,
                            "detail": detail + " — excluded, weights renormalised",
                            "input": FACTOR_INPUTS[key](obs)})
            continue
        eff_w = weights[key] / available_weight if available_weight else 0
        contribution = score * eff_w
        total += contribution
        factors.append({"key": key, "factor": key.title(), "available": True,
                        "score": round(score), "weight": weights[key],
                        "effective_weight": round(eff_w, 3),
                        "contribution": round(contribution, 1),
                        "points": round(contribution),
                        "detail": detail, "input": FACTOR_INPUTS[key](obs)})

    score = round(total) if available_weight else None
    level = level_for(score)
    hazards = _hazards(obs, raw)
    top = max((f for f in factors if f["available"]),
              key=lambda f: f["contribution"], default=None)
    completeness = round(100 * available_weight / sum(weights.values())) if weights else 0
    return {
        "score": score, "level": level,
        "condition": classify(obs.get("weather_code")),
        "icon": icon(obs.get("weather_code")),
        "factors": sorted(factors, key=lambda f: -(f["contribution"] or 0)),
        "top_contributor": top["key"] if top else None,
        "hazards": hazards,
        "recommendations": _recommendations(level, hazards, obs),
        "missing_factors": missing,
        "data_completeness_pct": completeness,
        "confidence": "high" if completeness == 100 else
                      "medium" if completeness >= 70 else "low",
        "weights": weights,
        "formula": "Risk = Temperature×0.25 + Wind×0.20 + Precipitation×0.25 + Visibility×0.30",
        "method": "Deterministic weighted scoring in Python. Prototype engineering "
                  "thresholds, not official meteorological/medical warnings.",
    }


def _hazards(obs, raw):
    hazards = []
    temp, feels = obs.get("temperature_c"), obs.get("feels_like_c")
    effective = feels if feels is not None else temp
    if effective is not None and effective <= -10:
        hazards.append("Severe cold / frostbite risk")
    elif effective is not None and effective <= 0:
        hazards.append("Freezing temperatures")
    precip, humidity, code = obs.get("precipitation_mm"), obs.get("humidity_pct"), obs.get("weather_code")
    if temp is not None and -3 <= temp <= 1 and ((precip or 0) > 0 or (humidity or 0) >= 85
                                                 or code in FREEZING_RAIN_CODES):
        hazards.append("Black ice on roads/pavements")
    if code in FREEZING_RAIN_CODES:
        hazards.append("Freezing rain / ice accretion")
    if (obs.get("snowfall_cm") or 0) > 0 or code in SNOW_CODES:
        hazards.append("Snowfall / slippery surfaces")
    vis = obs.get("visibility_m")
    if (vis is not None and vis < 200) or (vis is None and code in FOG_CODES):
        hazards.append("Dense fog" if vis is not None and vis < 200 else "Fog / low visibility")
    elif vis is not None and vis < 1000:
        hazards.append("Fog / low visibility")
    if (obs.get("gust_kmh") or 0) >= 50 or (obs.get("wind_kmh") or 0) >= 40:
        hazards.append("Strong wind / dangerous gusts")
    return hazards


def _recommendations(level, hazards, obs):
    recs = []
    if level in ("High", "Severe"):
        recs.append("Consider delaying non-essential travel; review conditions before departure.")
    if any("ice" in h.lower() or "slippery" in h.lower() for h in hazards):
        recs += ["Allow additional travel time; slow down well before junctions.",
                 "Walk with short, flat steps; wear shoes with grip."]
    if any("fog" in h.lower() or "visibility" in h.lower() for h in hazards):
        recs += ["Use dipped headlights/fog lights; increase following distance.",
                 "Pedestrians/cyclists: wear reflective clothing."]
    if any("cold" in h.lower() or "freezing" in h.lower() for h in hazards):
        recs += ["Layer clothing, cover head/hands/ears; check on vulnerable neighbours."]
    if any("snow" in h.lower() for h in hazards):
        recs.append("Clear snow/ice from vehicle windows and lights before driving.")
    if any("wind" in h.lower() or "gust" in h.lower() for h in hazards):
        recs.append("Secure loose outdoor items; beware falling branches.")
    if not recs:
        recs = ["Weather-based risk looks manageable — still check official warnings "
                "and road conditions before travelling."]
    recs.append("This is a weather-based assessment, not an official road-safety authority.")
    return recs
