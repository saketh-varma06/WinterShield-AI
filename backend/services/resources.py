"""Emergency resource discovery from OpenStreetMap (Overpass API).
Real mapped facilities only — availability/opening status is NOT claimed.
"""
from __future__ import annotations
import time
from datetime import datetime, timezone

import requests

OVERPASS_MIRRORS = ["https://overpass-api.de/api/interpreter",
                    "https://overpass.kumi.systems/api/interpreter"]
_cache = {}


def nearby(lat: float, lon: float, radius_m: int = 12000):
    key = (round(lat, 2), round(lon, 2), radius_m)
    if key in _cache and time.time() - _cache[key][0] < 1800:
        return _cache[key][1]
    query = f"""
    [out:json][timeout:20];
    (
      node["amenity"~"hospital|police|fire_station"](around:{radius_m},{lat},{lon});
      way["amenity"~"hospital|police|fire_station"](around:{radius_m},{lat},{lon});
    );
    out center 40;
    """
    elements, last_error = None, None
    for mirror in OVERPASS_MIRRORS:
        try:
            r = requests.post(mirror, data={"data": query}, timeout=25,
                              headers={"User-Agent": "WinterShieldAI/1.0 (Winter Hacks 2026)"})
            r.raise_for_status()
            elements = r.json().get("elements", [])
            break
        except requests.RequestException as e:
            last_error = e
    if elements is None:
        raise RuntimeError(f"OpenStreetMap lookup unavailable: {last_error}")

    import math
    def dist_km(la, lo):
        p = math.radians
        a = math.sin(p(la - lat) / 2) ** 2 + math.cos(p(lat)) * math.cos(p(la)) * math.sin(p(lo - lon) / 2) ** 2
        return round(6371 * 2 * math.asin(math.sqrt(a)), 1)

    out = []
    for el in elements:
        tags = el.get("tags", {})
        la = el.get("lat") or el.get("center", {}).get("lat")
        lo = el.get("lon") or el.get("center", {}).get("lon")
        if la is None:
            continue
        out.append({
            "name": tags.get("name", "Unnamed facility"),
            "type": tags.get("amenity"),
            "latitude": la, "longitude": lo,
            "distance_km": dist_km(la, lo),
            "phone": tags.get("phone") or tags.get("contact:phone"),
            "address": ", ".join(filter(None, [tags.get("addr:street"), tags.get("addr:city")])),
        })
    out.sort(key=lambda x: x["distance_km"])
    result = {
        "resources": out[:30],
        "source": "OpenStreetMap contributors (Overpass API)",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "note": "Mapped facilities only. Opening status and availability are not verified — "
                "call ahead, or your local emergency number in an emergency.",
    }
    _cache[key] = (time.time(), result)
    return result
