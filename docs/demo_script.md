# 3-minute demo script

**Setup:** `.venv/bin/python backend/app.py` → open http://localhost:5000.
Have "Reykjavik" and "Shimla → Manali" ready. (If venue Wi-Fi is weak, pre-load
both once — weather is cached 10 minutes.)

1. **Problem (20s).** "Weather apps give numbers. WinterShield gives decisions:
   how risky, why, and what to do — for a place and for a journey."
2. **Intelligence (40s).** Search **Reykjavik**. Point at live temperature/feels-like,
   visibility, source + timestamp. "Real Open-Meteo data, no hard-coding."
3. **Explainable risk (40s).** The gauge + four factor cards. "Deterministic Python:
   Temperature×0.25 + Wind×0.20 + Precipitation×0.25 + Visibility×0.30. Biggest
   contributor is highlighted; missing data is flagged, never treated as zero.
   An LLM never invents this score."
4. **Journey (50s).** Journey tab → **Shimla → Manali** (select from suggestions).
   Real OSRM route on the map, distance/duration, risk at 5 sampled points,
   highest-risk segment, and now-vs-+3h departure advice. "Weather-based only —
   we don't fake traffic or closures."
5. **Copilot (30s).** Click *"Why is the current risk level what it is?"* then
   *"Give me a preparation checklist"*. Note the engine label (Bedrock if deployed,
   rule engine locally) and grounding in live values.
6. **Close (20s).** Reports/check-ins tabs in one line each; About tab shows honest
   integration status. "Local today, one `make deploy` to Lambda + API Gateway +
   DynamoDB + SNS + S3 + Bedrock via SAM."

**If asked "is AWS live?"** — answer from `/api/health`: only claim what's true.
