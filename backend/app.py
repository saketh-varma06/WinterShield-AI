"""WinterShield AI — Flask REST API.

Run locally:  python backend/app.py   (serves API + frontend on :5000)
In AWS this same app runs behind API Gateway + Lambda (see infra/).
Secrets come from environment variables only. If API_KEY is set, write
endpoints require header  X-API-Key: <key>.
"""
from __future__ import annotations
import os
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

from services import aws_integrations, copilot, resources, weather
from services.store import make_store
from services.weather import WeatherUnavailable

_HERE = os.path.dirname(os.path.abspath(__file__))
# Local dev: ../frontend. Lambda package: ./frontend (copied in at deploy time).
FRONTEND = next(p for p in (os.path.join(_HERE, "..", "frontend"),
                            os.path.join(_HERE, "frontend")) if os.path.isdir(p))
REPORT_TYPES = {"fog", "blocked_road", "slippery_surface", "ice", "snow", "flooding", "other"}
SEVERITIES = {"low", "medium", "high"}


def create_app(store=None):
    app = Flask(__name__)
    CORS(app, resources={r"/api/*": {"origins": os.getenv("CORS_ORIGINS", "*")}})
    store = store or make_store()
    _hits = {}

    @app.before_request
    def rate_limit():
        # Basic per-IP limit (120 req/min) — protects upstream free APIs.
        if not request.path.startswith("/api/"):
            return None
        import time as _t
        now, ip = _t.time(), request.remote_addr or "unknown"
        window = [t for t in _hits.get(ip, []) if now - t < 60]
        if len(window) >= int(os.getenv("RATE_LIMIT_PER_MIN", "120")):
            return jsonify({"error": "Rate limit exceeded, try again shortly"}), 429
        window.append(now)
        _hits[ip] = window
        app.logger.info("%s %s", request.method, request.path)
        return None
    app.config["STORE"] = store

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return resp

    def err(msg, code=400):
        return jsonify({"error": msg}), code

    def require_key():
        key = os.getenv("API_KEY")
        if key and request.headers.get("X-API-Key") != key:
            return err("Missing or invalid X-API-Key", 401)
        return None

    def latlon(args):
        try:
            lat, lon = float(args["lat"]), float(args["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        return lat, lon

    def clean_text(v, max_len):
        return str(v).strip()[:max_len] if v is not None else ""

    # ---------------- frontend ----------------
    @app.get("/")
    def index():
        return send_from_directory(FRONTEND, "index.html")

    @app.get("/<path:path>")
    def static_files(path):
        if path.startswith("api/"):
            return err("Not found", 404)
        return send_from_directory(FRONTEND, path)

    # ---------------- meta ----------------
    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "WinterShield AI",
                        "time": datetime.now(timezone.utc).isoformat(),
                        "aws": aws_integrations.status(),
                        "storage": "dynamodb" if aws_integrations.status()["dynamodb"] else "sqlite-local"})

    @app.get("/api/geocode")
    @app.get("/api/location")
    def geocode():
        q = clean_text(request.args.get("q"), 80)
        if len(q) < 2:
            return err("Query 'q' must be at least 2 characters")
        try:
            return jsonify({"results": weather.geocode(q)})
        except WeatherUnavailable as e:
            return err(str(e), 502)

    # ---------------- 1. Winter Intelligence ----------------
    @app.get("/api/weather")
    def get_weather():
        ll = latlon(request.args)
        if not ll:
            return err("Valid lat/lon query parameters required")
        try:
            data = weather.fetch_weather(*ll, force=request.args.get("refresh") == "true")
        except WeatherUnavailable as e:
            return err(str(e), 502)
        store.put("assessment", {
            "latitude": ll[0], "longitude": ll[1],
            "place": clean_text(request.args.get("place"), 80),
            "score": data["risk"]["score"], "level": data["risk"]["level"],
            "condition": data["risk"]["condition"],
            "temperature_c": data["current"]["temperature_c"],
        })
        return jsonify(data)

    @app.get("/api/risk")
    def get_risk():
        ll = latlon(request.args)
        if not ll:
            return err("Valid lat/lon query parameters required")
        try:
            data = weather.fetch_weather(*ll)
        except WeatherUnavailable as e:
            return err(str(e), 502)
        return jsonify({"location": data["location"], "observed_at": data["observed_at"],
                        "source": data["source"], "current": data["current"],
                        "risk": data["risk"]})

    @app.get("/api/route")
    def get_route():
        try:
            start = {"latitude": float(request.args["start_lat"]),
                     "longitude": float(request.args["start_lon"])}
            end = {"latitude": float(request.args["end_lat"]),
                   "longitude": float(request.args["end_lon"])}
        except (KeyError, TypeError, ValueError):
            return err("start_lat/start_lon/end_lat/end_lon are required numbers")
        for p in (start, end):
            if not (-90 <= p["latitude"] <= 90 and -180 <= p["longitude"] <= 180):
                return err("Coordinates out of range")
        try:
            return jsonify(weather.route(start, end))
        except WeatherUnavailable as e:
            return err(str(e), 502)

    # ---------------- 2. Journey Risk ----------------
    @app.post("/api/journey")
    @app.post("/api/journey/analyze")
    def journey():
        body = request.get_json(silent=True) or {}

        def as_place(v):
            """Accept a picker-selected place object or a free-text name."""
            if isinstance(v, dict) and v.get("latitude") is not None:
                ll = latlon({"lat": v.get("latitude"), "lon": v.get("longitude")})
                if ll:
                    return {"name": clean_text(v.get("name"), 80) or "Selected place",
                            "admin1": clean_text(v.get("admin1"), 80),
                            "country": clean_text(v.get("country"), 80),
                            "latitude": ll[0], "longitude": ll[1]}
                return None
            return clean_text(v, 80)

        origin_in, dest_in = as_place(body.get("origin")), as_place(body.get("destination"))
        if not origin_in or not dest_in:
            return err("origin and destination are required")
        try:
            if isinstance(origin_in, dict) and isinstance(dest_in, dict):
                origin, dest = origin_in, dest_in
            else:
                origins = [origin_in] if isinstance(origin_in, dict) else weather.geocode(origin_in, 5)
                dests = [dest_in] if isinstance(dest_in, dict) else weather.geocode(dest_in, 5)
                if not origins:
                    return err(f"Could not find origin '{origin_in}'", 404)
                if not dests:
                    return err(f"Could not find destination '{dest_in}'", 404)
                # Disambiguate same-name places (e.g. Manali HP vs Manali TN):
                # closest candidate pair wins; chosen region is reported back.
                import math
                origin, dest = min(((o, d) for o in origins for d in dests),
                                   key=lambda pair: math.hypot(
                                       pair[0]["latitude"] - pair[1]["latitude"],
                                       pair[0]["longitude"] - pair[1]["longitude"]))
            rt = weather.route(origin, dest)
            points = []
            labels = ["Origin", "Quarter point", "Midpoint", "Three-quarter point", "Destination"]
            conditions = weather.fetch_current_multi(rt["sample_points"])
            for i, (p, w) in enumerate(zip(rt["sample_points"], conditions)):
                label = labels[i] if len(rt["sample_points"]) == 5 else f"Point {i + 1}"
                if i == 0:
                    label = f"Origin — {origin['name']}, {origin.get('admin1') or origin.get('country') or ''}"
                if i == len(rt["sample_points"]) - 1:
                    label = f"Destination — {dest['name']}, {dest.get('admin1') or dest.get('country') or ''}"
                points.append({"label": label, **p,
                               "temperature_c": w["current"]["temperature_c"],
                               "feels_like_c": w["current"]["feels_like_c"],
                               "wind_kmh": w["current"]["wind_kmh"],
                               "visibility_m": w["current"]["visibility_m"],
                               "condition": w["risk"]["condition"],
                               "icon": w["risk"]["icon"],
                               "forecast_plus_3h": w["forecast_plus_3h"],
                               "risk": w["risk"]})
        except WeatherUnavailable as e:
            return err(str(e), 502)
        worst = max(points, key=lambda p: p["risk"]["score"] or 0)
        worst_later = max(points, key=lambda p: p["forecast_plus_3h"]["risk_score"] or 0)
        hazards = sorted({h for p in points for h in p["risk"]["hazards"]})
        prep = copilot.checklist({"risk": worst["risk"]}, activity="driving")
        now_score, later_score = worst["risk"]["score"], worst_later["forecast_plus_3h"]["risk_score"]
        trend = ("improving" if later_score < now_score - 5 else
                 "worsening" if later_score > now_score + 5 else " broadly stable").strip()
        saved = store.put("journey", {
            "origin": origin.get("name"), "destination": dest.get("name"),
            "distance_km": rt["distance_km"], "duration_min": rt["duration_min"],
            "overall_level": worst["risk"]["level"], "overall_score": now_score,
            "worst_point": worst["label"]})
        return jsonify({
            "origin": origin, "destination": dest,
            "distance_km": rt["distance_km"], "duration_min": rt["duration_min"],
            "geometry": rt["geometry"], "points": points,
            "overall": {"level": worst["risk"]["level"], "score": now_score,
                        "worst_point": worst["label"], "hazards": hazards},
            "highest_risk_segment": {"label": worst["label"],
                                     "latitude": worst["latitude"],
                                     "longitude": worst["longitude"],
                                     "score": now_score, "level": worst["risk"]["level"]},
            "departure_comparison": {
                "now_worst_score": now_score,
                "plus_3h_worst_score": later_score,
                "plus_3h_worst_point": worst_later["label"],
                "trend": trend,
                "advice": ("Conditions look better in ~3 hours — consider delaying departure."
                           if trend == "improving" else
                           "Conditions may worsen in ~3 hours — departing sooner or "
                           "delaying to tomorrow may be safer; recheck before leaving."
                           if trend == "worsening" else
                           "Near-term forecast is broadly stable — still recheck before departure.")},
            "recommendations": worst["risk"]["recommendations"],
            "preparation": prep,
            "saved_journey_id": saved["id"],
            "storage": "dynamodb" if aws_integrations.status()["dynamodb"] else "sqlite-local",
            "sources": [rt["source"], weather.SOURCE],
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "note": "Weather-based assessment only: no traffic, road-closure or live "
                    "road-condition data is integrated. Favourable weather does not "
                    "guarantee a safe route. Follow official warnings.",
        })

    # ---------------- 3. Copilot ----------------
    @app.post("/api/copilot")
    @app.post("/api/assistant/chat")
    def copilot_chat():
        body = request.get_json(silent=True) or {}
        message = clean_text(body.get("message"), 1000)
        if not message:
            return err("message is required")
        context = body.get("context") or {}
        # If the client sent coordinates instead of context, fetch live context.
        if not context.get("risk") and body.get("lat") is not None:
            ll = latlon({"lat": body.get("lat"), "lon": body.get("lon")})
            if ll:
                try:
                    w = weather.fetch_weather(*ll)
                    context = {"current": w["current"], "risk": w["risk"]}
                except WeatherUnavailable:
                    context = {}
        result = copilot.answer(message, context)
        result["checklist"] = copilot.checklist(
            context,
            activity=clean_text(body.get("activity"), 20) or "general",
            vulnerable=bool(body.get("vulnerable")))
        return jsonify(result)

    # ---------------- 4. Community reports ----------------
    @app.get("/api/reports")
    @app.get("/api/community/reports")
    def list_reports():
        return jsonify({"reports": store.list("report")})

    @app.post("/api/reports")
    @app.post("/api/community/report")
    def create_report():
        denied = require_key()
        if denied:
            return denied
        body = request.get_json(silent=True) or {}
        ll = latlon({"lat": body.get("latitude"), "lon": body.get("longitude")})
        rtype = clean_text(body.get("type"), 30)
        severity = clean_text(body.get("severity"), 10) or "medium"
        if not ll:
            return err("Valid latitude/longitude required")
        if rtype not in REPORT_TYPES:
            return err(f"type must be one of {sorted(REPORT_TYPES)}")
        if severity not in SEVERITIES:
            return err(f"severity must be one of {sorted(SEVERITIES)}")
        # Approximate location only: round to ~1 km grid for privacy.
        report = store.put("report", {
            "type": rtype, "severity": severity,
            "description": clean_text(body.get("description"), 500),
            "place": clean_text(body.get("place"), 80),
            "latitude": round(ll[0], 2), "longitude": round(ll[1], 2),
            "status": "unverified",  # community-submitted; never auto-verified
            "confirmations": 0,
        })
        if severity == "high":
            aws_integrations.sns_publish(
                "WinterShield: high-severity hazard report",
                f"{rtype} reported near {report['place'] or 'unknown place'}: {report['description']}")
        return jsonify(report), 201

    @app.post("/api/reports/<report_id>/confirm")
    def confirm_report(report_id):
        report = store.get("report", report_id)
        if not report:
            return err("Report not found", 404)
        report["confirmations"] = report.get("confirmations", 0) + 1
        if report["confirmations"] >= 3:
            report["status"] = "community-confirmed"
        return jsonify(store.put("report", report))

    # ---------------- 5. Check-ins ----------------
    @app.get("/api/checkins")
    def list_checkins():
        now = datetime.now(timezone.utc)
        out = []
        for c in store.list("checkin"):
            due = datetime.fromisoformat(c["due_at"])
            c["overdue"] = c["status"] == "pending" and due < now
            c["minutes_overdue"] = int((now - due).total_seconds() // 60) if c["overdue"] else 0
            out.append(c)
        return jsonify({"checkins": out,
                        "overdue_count": sum(1 for c in out if c["overdue"])})

    @app.post("/api/checkins")
    def create_checkin():
        denied = require_key()
        if denied:
            return denied
        body = request.get_json(silent=True) or {}
        name = clean_text(body.get("name"), 80)
        if not name:
            return err("name is required")
        try:
            hours = float(body.get("due_in_hours", 12))
            assert 0.1 <= hours <= 24 * 14
        except (TypeError, ValueError, AssertionError):
            return err("due_in_hours must be between 0.1 and 336")
        due = datetime.now(timezone.utc) + timedelta(hours=hours)
        checkin = store.put("checkin", {
            "name": name,
            "trusted_contact": clean_text(body.get("trusted_contact"), 120),
            "note": clean_text(body.get("note"), 300),
            "due_at": due.isoformat(), "status": "pending",
            "notify_consent": bool(body.get("notify_consent")),
        })
        return jsonify(checkin), 201

    @app.post("/api/checkins/<checkin_id>/complete")
    def complete_checkin(checkin_id):
        c = store.get("checkin", checkin_id)
        if not c:
            return err("Check-in not found", 404)
        c["status"] = "completed"
        c["completed_at"] = datetime.now(timezone.utc).isoformat()
        return jsonify(store.put("checkin", c))

    @app.post("/api/checkins/alert-overdue")
    def alert_overdue():
        """Publish overdue check-ins to SNS (genuine AWS path when configured)."""
        denied = require_key()
        if denied:
            return denied
        now = datetime.now(timezone.utc)
        overdue = [c for c in store.list("checkin")
                   if c["status"] == "pending" and datetime.fromisoformat(c["due_at"]) < now
                   and c.get("notify_consent")]
        if not overdue:
            return jsonify({"alerted": 0, "note": "No overdue check-ins with notification consent"})
        msg = "\n".join(f"- {c['name']} (due {c['due_at']}, contact: {c['trusted_contact'] or 'none'})"
                        for c in overdue)
        result = aws_integrations.sns_publish("WinterShield: overdue check-ins", msg)
        return jsonify({"alerted": len(overdue) if result["sent"] else 0, "sns": result})

    # ---------------- 6. Emergency resources ----------------
    @app.get("/api/resources")
    def get_resources():
        ll = latlon(request.args)
        if not ll:
            return err("Valid lat/lon query parameters required")
        try:
            return jsonify(resources.nearby(*ll))
        except RuntimeError as e:
            return err(str(e), 502)

    # ---------------- 7. Analytics ----------------
    @app.get("/api/analytics")
    def analytics():
        reports = store.list("report")
        assessments = store.list("assessment", limit=100)
        checkins = store.list("checkin")
        now = datetime.now(timezone.utc)
        data = {
            "reports_total": len(reports),
            "reports_by_type": dict(Counter(r["type"] for r in reports)),
            "reports_by_status": dict(Counter(r["status"] for r in reports)),
            "assessments_total": len(assessments),
            "recent_assessments": assessments[:20],
            "average_risk_score": round(
                sum(a["score"] for a in assessments) / len(assessments), 1) if assessments else None,
            "risk_level_counts": dict(Counter(a["level"] for a in assessments)),
            "checkins_total": len(checkins),
            "checkins_overdue": sum(
                1 for c in checkins if c["status"] == "pending"
                and datetime.fromisoformat(c["due_at"]) < now),
            "generated_at": now.isoformat(),
        }
        if request.args.get("archive") == "true":
            data["s3_archive"] = aws_integrations.s3_archive(
                f"analytics/{now.strftime('%Y%m%dT%H%M%S')}.json", data)
        return jsonify(data)

    @app.errorhandler(404)
    def not_found(_):
        return err("Not found", 404)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
