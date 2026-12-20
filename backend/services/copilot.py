"""AI Winter Safety Copilot.

Grounded by design: it only speaks about weather using the live observation
+ risk assessment passed in as context. With BEDROCK_MODEL_ID set it answers
via Amazon Bedrock (Converse API) under a strict grounding system prompt;
otherwise a deterministic rule-based engine answers from the same context.
The response always states which engine produced it.
"""
from __future__ import annotations
from . import aws_integrations

SYSTEM = (
    "You are WinterShield AI's winter safety copilot. Answer ONLY from the "
    "weather context provided. Never invent weather observations, warnings, "
    "road closures or emergency-service availability. If the context does not "
    "contain the answer, say so. Give practical, concise safety guidance. "
    "For emergencies, tell the user to contact their local emergency number."
)


def checklist(context: dict, activity: str = "general", vulnerable: bool = False):
    risk = (context or {}).get("risk", {})
    hazards = " ".join(risk.get("hazards", [])).lower()
    items = ["Warm layered clothing (base layer, insulation, windproof outer)",
             "Hat, gloves and warm socks", "Charged phone + power bank",
             "Water and a snack", "Torch/headlamp"]
    if "ice" in hazards or "slippery" in hazards:
        items += ["Shoes/boots with deep tread (or ice grips)",
                  "Walk like a penguin: short flat steps, hands free"]
    if "fog" in hazards or "visibility" in hazards:
        items += ["Reflective clothing / hi-vis", "Check lights work before leaving"]
    if "snow" in hazards:
        items += ["Waterproof boots", "Allow double journey time"]
    if activity == "driving":
        items += ["Ice scraper + de-icer", "Blanket in the car", "Fuel/charge above half",
                  "Clear ALL windows, lights and number plate before driving"]
    if activity == "cycling":
        items += ["Helmet", "Front + rear lights", "Avoid painted lines/metal covers — extra slippery"]
    if vulnerable:
        items += ["Tell a trusted contact your plan and expected return time",
                  "Carry medication + a written list of conditions/contacts",
                  "Use the Check-ins tab so someone notices if you're overdue"]
    if risk.get("level") in ("High", "Severe"):
        items.insert(0, "⚠️ Risk is " + risk["level"] + " — strongly consider postponing")
    return items


def _rule_answer(message: str, context: dict) -> str:
    m = message.lower()
    risk = (context or {}).get("risk")
    cur = (context or {}).get("current", {})
    if not risk:
        return ("I don't have live weather context yet — search a place on the "
                "dashboard first, then ask me again and I'll answer from real data.")
    summary = (f"Current risk is {risk['level']} ({risk['score']}/100), "
               f"{risk['condition'].lower()}, {cur.get('temperature_c')}°C "
               f"(feels like {cur.get('feels_like_c')}°C).")
    if "wind" in m and ("cold" in m or "affect" in m or "exposure" in m):
        return (summary + f" Wind strips the warm air layer from skin, so {cur.get('temperature_c')}°C "
                f"feels like {cur.get('feels_like_c')}°C here. That accelerates heat loss and "
                "frostbite risk — a windproof outer layer and covering exposed skin matter "
                "more than one thick layer.")
    if "visibility" in m or "fog" in m:
        vis = cur.get("visibility_m")
        return (summary + f" Visibility is currently {round(vis) if vis is not None else 'not reported'} m. "
                "Below 1000 m is fog: you see hazards later, braking distances effectively grow, "
                "and other drivers see you later. Slow down, use dipped/fog lights, double your "
                "following gap, and consider delaying if it is under ~200 m.")
    if any(k in m for k in ("good time", "should i travel", "travel now", "depart")):
        verdict = {"Low": "Weather-based risk is low right now.",
                   "Moderate": "Travel is possible with extra care and time.",
                   "High": "Consider delaying if your trip is not essential.",
                   "Severe": "Strongly consider postponing travel."}.get(risk["level"], "")
        return summary + " " + verdict + " " + " ".join(risk["recommendations"]) + \
            " Check the Journey tab for conditions along your route and the +3h comparison."
    if any(k in m for k in ("checklist", "prepare", "pack", "bring", "wear", "check before")):
        activity = "driving" if "driv" in m or "car" in m else \
                   "cycling" if "cycl" in m or "bike" in m else "general"
        items = checklist(context, activity)
        return summary + "\n\nYour preparation checklist:\n" + "\n".join(f"• {i}" for i in items)
    if any(k in m for k in ("drive", "driving", "car", "road", "journey", "travel")):
        extra = " Use the Journey tab to compare conditions along your actual route."
        return summary + " " + " ".join(risk["recommendations"]) + extra
    if any(k in m for k in ("elderly", "grandma", "grandpa", "parent", "vulnerable", "neighbour", "neighbor")):
        return (summary + " For vulnerable people: check heating works, keep paths gritted/clear, "
                "ensure food/medication for 48h, and set up a voluntary check-in in the Check-ins tab "
                "so an overdue check-in is visible to a trusted contact.")
    if any(k in m for k in ("emergency", "help", "accident", "injured")):
        return ("If someone is in immediate danger, call your local emergency number now. "
                "I can't dispatch help or verify service availability. " + summary)
    if any(k in m for k in ("why", "risk", "score", "safe", "danger")):
        if risk["factors"]:
            why = "; ".join(
                f"{f['factor']} {f['score']}/100 × weight {f['weight']} = {f['contribution']} pts ({f['detail']})"
                if f.get("available", True) else f"{f['factor']}: unavailable, excluded"
                for f in risk["factors"])
            return summary + f"\n\nWhy this score (deterministic Python model, not AI-generated): {why}."
        return summary + " No significant winter hazard factors were detected in the current observation."
    return summary + " " + " ".join(risk["recommendations"]) + \
        "\n\nAsk me about driving, a preparation checklist, vulnerable people, or why the risk score is what it is."


def answer(message: str, context: dict) -> dict:
    try:
        text = aws_integrations.bedrock_answer(
            SYSTEM, f"Weather context (live): {context}\n\nUser: {message}")
        if text:
            return {"reply": text, "engine": "Amazon Bedrock (grounded in live context)"}
    except Exception:
        pass  # fall through to the deterministic engine, labelled honestly
    return {"reply": _rule_answer(message, context),
            "engine": "WinterShield rule engine (set BEDROCK_MODEL_ID for Bedrock)"}
