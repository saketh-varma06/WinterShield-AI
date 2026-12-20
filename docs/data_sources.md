# Data sources

| Data | Source | Key needed | Notes |
|---|---|---|---|
| Current/hourly/daily weather | Open-Meteo Forecast API | No | Live model data; source + observed/fetched time shown in UI |
| Place search | Open-Meteo Geocoding API | No | Real lat/lon; same-name places disambiguated |
| Driving route | OSRM (OpenStreetMap roads) | No | Real geometry/distance/duration; no traffic data |
| Map tiles | OpenStreetMap via CARTO basemaps | No | Attribution in map |
| Emergency resources | OpenStreetMap Overpass API | No | Mapped facilities only; availability NOT verified |
| Community reports / check-ins | User-submitted | — | Labelled unverified; demo entries say so |
| AI explanations | Amazon Bedrock (optional) | AWS | Falls back to rule engine; engine labelled per reply |

Nothing is hard-coded or simulated in the weather path. If an upstream API
fails or rate-limits, the API returns a clear 502 and the UI shows the error
with an empty/loading state instead of fake data.
