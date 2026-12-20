# Architecture

```
┌──────────────────────── Browser ────────────────────────┐
│ index.html · style.css · app.js (vanilla JS)            │
│ Leaflet + OpenStreetMap tiles · Chart.js                │
│ Tabs: Intelligence · Journey · Copilot · Reports ·      │
│       Check-ins · Resources · Analytics · About         │
└──────────────────────┬──────────────────────────────────┘
                       │ REST / JSON (no secrets in browser)
┌──────────────────────▼──────────────────────────────────┐
│ Flask API  backend/app.py                               │
│ validation · rate limit · CORS · security headers       │
│ services/weather.py     Open-Meteo + OSRM, 10-min cache │
│ services/risk_engine.py deterministic weighted scoring  │
│ services/copilot.py     Bedrock if configured, else     │
│                         grounded rule engine            │
│ services/resources.py   OSM Overpass                    │
│ services/store.py       DynamoDB | SQLite (same API)    │
│ services/aws_integrations.py  SNS · Bedrock · S3        │
└──────┬───────────────────────────────┬──────────────────┘
       │ local                         │ AWS (SAM, infra/template.yaml)
   SQLite file                 API Gateway → Lambda (serverless-wsgi)
                               → DynamoDB · SNS · S3 · Bedrock
```

## Data model (single-table)
`pk` = collection (`report` | `checkin` | `assessment` | `journey`), `sk` = id,
`payload` = JSON document. Locally the identical shape lives in one SQLite table,
so switching to DynamoDB is an env var (`USE_DYNAMODB=true`), not a rewrite.

## Key decisions
- **Deterministic risk, LLM only explains.** The score is auditable Python;
  Bedrock/rule copilot receives it as context and cannot change it.
- **Batched journey weather.** All 5 route points in one Open-Meteo request
  (comma-separated coordinates) to respect free-tier rate limits.
- **Missing data honesty.** Unavailable factors are excluded, weights
  renormalised, completeness/confidence shown.
- **Privacy.** Report locations rounded to ~1 km; check-ins voluntary;
  no precise location history stored.
