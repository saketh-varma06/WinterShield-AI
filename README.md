# ❄️ WinterShield AI — Intelligent Winter Risk Prediction & Travel Safety Platform

**Winter Hacks 2026** · Team: Saketh Varma Kandakatla, Vasanth Kumar Chittibommala, Ruthvik Reddy Jaitaram, Pradeep Gupta · Real weather, explainable risk, real routes, grounded AI copilot.

WinterShield AI turns raw winter weather data into decisions: *How risky is it here, why,
how does risk change along my journey, should I leave now or in 3 hours, and what should
I do about it?*

## Problem
Fog, black ice, snow and extreme cold cause travel disruption and injuries every winter.
Weather apps show numbers; people need understandable, journey-specific risk guidance.

## Solution — four core modules (all functional)
1. **Winter Intelligence Engine** — search any place (Open-Meteo Geocoding), live weather
   (temperature, feels-like, humidity, wind/gusts, precipitation, rainfall, snowfall,
   visibility, condition + icon), hourly 24h forecast + risk trend, 7-day outlook,
   source + observed/fetched timestamps, refresh button.
2. **Explainable Winter Risk Engine** — deterministic Python weighted model
   `Risk = Temperature×0.25 + Wind×0.20 + Precipitation×0.25 + Visibility×0.30`,
   each factor 0–100 with contribution bars, actual input values, top contributor,
   hazards and recommendations. Missing variables are excluded with weights
   renormalised and completeness/confidence reported — never silently zero.
   *Prototype engineering thresholds, not official warnings. No LLM computes the score.*
3. **Smart Journey Risk Analyzer** — origin/destination pickers, real OSRM driving route
   on a Leaflet/OpenStreetMap map, distance/duration, weather + risk at 5 sampled route
   points (one batched Open-Meteo request), highest-risk segment, now-vs-+3h departure
   comparison, preparation checklist. Weather-based only — no traffic/closure claims.
4. **AI Winter Safety Copilot** — chat with suggested questions, grounded in the live
   weather + risk context. Amazon Bedrock (Converse API) when `BEDROCK_MODEL_ID` is set;
   otherwise a deterministic rule engine. Every reply labels which engine answered.
   It never invents weather or emergency availability and cannot override the risk engine.

**Secondary modules:** community hazard reports (unverified → community-confirmed at 3
confirmations, ~1 km location rounding, map markers), voluntary trusted-contact
check-ins with overdue detection (+ SNS alert path), emergency resources from
OpenStreetMap (source + fetch time, availability never fabricated), analytics
(report stats, historical assessments, optional S3 archive).

## Architecture
```
Browser (HTML/CSS/vanilla JS, Leaflet, Chart.js)
   │  REST/JSON
Flask API (backend/app.py) ── services/
   ├─ weather.py        Open-Meteo forecast/geocoding, OSRM routing, caching
   ├─ risk_engine.py    deterministic weighted scoring (unit-tested)
   ├─ copilot.py        Bedrock-or-rules grounded assistant
   ├─ resources.py      OpenStreetMap Overpass lookup
   ├─ store.py          DynamoDB (AWS) / SQLite (local), same interface
   └─ aws_integrations.py  SNS publish, Bedrock converse, S3 archive (env-gated)
AWS (infra/template.yaml, SAM): API Gateway → Lambda (serverless-wsgi)
   → DynamoDB single table + SNS topic + S3 bucket (+ Bedrock IAM)
```
See `docs/architecture.md`, `docs/data_sources.md`, `docs/aws_deployment.md`, `docs/demo_script.md`.

## API
| Endpoint | Purpose |
|---|---|
| `GET /api/health` | status, storage mode, which AWS services are configured |
| `GET /api/location?q=` (alias `/api/geocode`) | place search |
| `GET /api/weather?lat=&lon=&place=&refresh=true` | live weather + risk + hourly/daily |
| `GET /api/risk?lat=&lon=` | risk assessment only |
| `GET /api/route?start_lat=&start_lon=&end_lat=&end_lon=` | OSRM route |
| `POST /api/journey/analyze` `{origin, destination}` (names or picker objects) | journey risk |
| `POST /api/assistant/chat` `{message, context, activity}` | copilot |
| `POST /api/community/report` · `GET /api/community/reports` | hazard reports |
| `POST /api/checkins` · `GET /api/checkins` · `POST /api/checkins/<id>/complete` | check-ins |
| `GET /api/resources?lat=&lon=` | OSM emergency resources |
| `GET /api/analytics` (`?archive=true` → S3) | stats + history |

Validation, proper status codes, timeouts, per-IP rate limit (120/min), security
headers, optional `X-API-Key` on write endpoints.

## Run locally (2 minutes)
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python backend/app.py        # http://localhost:5000
.venv/bin/python -m pytest tests/ -v   # 19 tests
```
No API keys needed locally: Open-Meteo/OSRM/OSM are key-free; storage is local SQLite
(clearly labelled in the UI); copilot uses the rule engine.

## Environment variables
See `.env.example`. All optional locally. In AWS they are set by the SAM template:
`USE_DYNAMODB`, `DYNAMODB_TABLE`, `SNS_TOPIC_ARN`, `S3_BUCKET`, `BEDROCK_MODEL_ID`,
`API_KEY`, `RISK_WEIGHTS` (JSON, e.g. `{"visibility":0.4}`), `CORS_ORIGINS`.
Credentials come from `aws configure` / the Lambda execution role — never code.

## Deploy to AWS
```bash
make deploy   # copies frontend into the Lambda bundle, sam build, sam deploy --guided
```
Details + Bedrock model-access and SNS subscription steps: `docs/aws_deployment.md`.

## What's live vs needs credentials (honest status)
| Integration | Status |
|---|---|
| Open-Meteo weather/geocoding, OSRM, OSM/Leaflet | ✅ live, verified |
| Risk engine, journey, copilot (rule engine), reports/check-ins (SQLite) | ✅ live, tested |
| DynamoDB / SNS / S3 / Bedrock | 🟡 code + SAM infra ready, activate via env vars; **not claimed live until deployed with AWS credentials** |

## Screenshots
Captured 18 Dec 2026 from the running app with live data.

![Dashboard — Reykjavik, explainable risk score](docs/screenshots/dashboard-reykjavik.png)

![Journey risk — Shimla to Manali, route sampled at five points](docs/screenshots/journey-shimla-manali.png)

![AI copilot — grounded answer explaining the risk score](docs/screenshots/copilot.png)

## Limitations
- Risk thresholds are prototype engineering values, not validated warnings.
- No traffic, road closures, live road conditions or official alert feeds.
- Community reports are unverified until community-confirmed; check-ins do not
  notify emergency services.
- Free upstream APIs can rate-limit; responses are cached (10 min) and errors are shown, never faked.

## Future improvements
Official warning feeds (e.g. IMD/NDMA CAP), road-surface temperature models,
push notifications, user accounts, historical risk ML calibration, multi-modal journeys.
