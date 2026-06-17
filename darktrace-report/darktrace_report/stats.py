"""Aggregate Darktrace API data into report statistics."""

from __future__ import annotations

from typing import Any

SCORE_BUCKET_ORDER = [
    "0-10",
    "11-20",
    "21-30",
    "31-40",
    "41-50",
    "51-60",
    "61-70",
    "71-80",
    "81-90",
    "91-100",
]

MODEL_CATEGORY_ORDER = ("Critical", "Suspicious", "Informational")
AI_INCIDENT_CATEGORY_ORDER = ("Critical", "Suspicious")
INVESTIGATION_ORDER = ("Positive", "Negative")


def normalize_score(raw: Any) -> int:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 0
    if 0 < val <= 1.0:
        val *= 100.0
    return max(0, min(100, int(round(val))))


def score_to_bucket(score: int) -> str:
    if score <= 10:
        return "0-10"
    if score <= 20:
        return "11-20"
    if score <= 30:
        return "21-30"
    if score <= 40:
        return "31-40"
    if score <= 50:
        return "41-50"
    if score <= 60:
        return "51-60"
    if score <= 70:
        return "61-70"
    if score <= 80:
        return "71-80"
    if score <= 90:
        return "81-90"
    return "91-100"


def _norm_category(raw: Any, *, allowed: tuple[str, ...], default: str) -> str:
    text = str(raw or "").strip().lower()
    for name in allowed:
        if text == name.lower():
            return name
    if text == "compliance":
        return "Informational" if "Informational" in allowed else default
    return default


def breach_category(breach: dict[str, Any]) -> str:
    model = breach.get("model") if isinstance(breach.get("model"), dict) else {}
    for node in (model.get("now"), model.get("then"), model):
        if not isinstance(node, dict):
            continue
        cat = node.get("category")
        if cat:
            return _norm_category(cat, allowed=MODEL_CATEGORY_ORDER, default="Informational")
    return _norm_category(breach.get("category"), allowed=MODEL_CATEGORY_ORDER, default="Informational")


def ai_incident_category(incident: dict[str, Any]) -> str:
    for key in ("groupCategory", "category", "groupcategory"):
        val = incident.get(key)
        if val:
            cat = _norm_category(val, allowed=AI_INCIDENT_CATEGORY_ORDER, default="Suspicious")
            if cat in AI_INCIDENT_CATEGORY_ORDER:
                return cat
    score = normalize_score(incident.get("groupScore") or incident.get("aiaScore") or incident.get("score"))
    return "Critical" if score >= 75 else "Suspicious"


def investigation_outcome(event: dict[str, Any]) -> str:
    for key in ("investigationOutcome", "outcome", "verdict", "result", "investigationResult"):
        val = str(event.get(key) or "").strip().lower()
        if val in ("positive", "true", "confirmed", "truepositive", "true_positive"):
            return "Positive"
        if val in ("negative", "false", "benign", "dismissed", "falsepositive", "false_positive"):
            return "Negative"
    cat = str(event.get("groupCategory") or event.get("category") or "").lower()
    if cat == "critical":
        return "Positive"
    if event.get("acknowledged") is True and cat == "suspicious":
        return "Positive"
    return "Negative"


def build_model_alert_stats(breaches: list[dict[str, Any]]) -> dict[str, Any]:
    categories = {name: 0 for name in MODEL_CATEGORY_ORDER}
    by_score = {bucket: {name: 0 for name in MODEL_CATEGORY_ORDER} for bucket in SCORE_BUCKET_ORDER}
    rows: list[dict[str, Any]] = []

    for breach in breaches:
        cat = breach_category(breach)
        score = normalize_score(breach.get("score") or breach.get("threatScore"))
        categories[cat] = categories.get(cat, 0) + 1
        by_score[score_to_bucket(score)][cat] += 1
        device = breach.get("device") if isinstance(breach.get("device"), dict) else {}
        model = breach.get("model") if isinstance(breach.get("model"), dict) else {}
        model_name = model.get("name")
        if not model_name and isinstance(model.get("then"), dict):
            model_name = model["then"].get("name")
        if not model_name and isinstance(model.get("now"), dict):
            model_name = model["now"].get("name")
        rows.append(
            {
                "pbid": breach.get("pbid"),
                "score": score,
                "category": cat,
                "model_name": model_name or "Unknown",
                "hostname": device.get("hostname") or breach.get("hostname"),
                "ip": device.get("ip") or breach.get("ip"),
                "time_ms": breach.get("time") or breach.get("creationTime"),
                "acknowledged": breach.get("acknowledged"),
            }
        )

    return {
        "total": len(breaches),
        "categories": categories,
        "by_score": by_score,
        "rows": rows,
        "footnote": (
            "Model Alerts 來自 Darktrace API GET /modelbreaches；"
            "等級取自 model.category（Critical / Suspicious / Informational）。"
        ),
    }


def build_ai_incident_stats(incidents: list[dict[str, Any]]) -> dict[str, Any]:
    categories = {name: 0 for name in AI_INCIDENT_CATEGORY_ORDER}
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []

    for item in incidents:
        gid = str(item.get("currentGroup") or item.get("groupid") or item.get("id") or item.get("uuid") or "")
        if gid and gid in seen:
            continue
        if gid:
            seen.add(gid)
        cat = ai_incident_category(item)
        categories[cat] += 1
        rows.append(
            {
                "group_id": gid,
                "category": cat,
                "title": item.get("title") or item.get("name"),
                "group_score": normalize_score(item.get("groupScore") or item.get("aiaScore")),
                "created_at_ms": item.get("createdAt") or item.get("creationTime"),
            }
        )

    return {
        "total": sum(categories.values()),
        "categories": categories,
        "rows": rows,
        "footnote": "AI Incidents 來自 GET /aianalyst/groups；等級依 groupCategory / category。",
    }


def build_investigation_stats(events: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes = {name: 0 for name in INVESTIGATION_ORDER}
    for event in events:
        outcomes[investigation_outcome(event)] += 1
    return {
        "total": len(events),
        "categories": outcomes,
        "footnote": (
            "Investigations 來自 GET /aianalyst/incidentevents；"
            "Positive/Negative 優先讀 API 的 outcome 欄位，否則依 groupCategory 推論。"
        ),
    }
