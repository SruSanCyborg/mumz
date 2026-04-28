"""
Scoring functions for Mumzworld eval harness.

Each function takes the model output and the golden expected dict,
and returns a score between 0.0 and 1.0.
"""
from __future__ import annotations
from typing import Any


# ── Triage metrics ────────────────────────────────────────

def score_route(actual_route: str, expected: dict) -> float:
    return 1.0 if actual_route == expected["route"] else 0.0


def score_urgency(actual_urgency: str | None, expected: dict) -> float | None:
    """
    Only scores when the expected route is 'medical'.
    Returns None for non-medical cases (excluded from average).
    Partial credit: urgent↔soon counts 0.5 (adjacent levels), urgent↔routine = 0.
    """
    if expected["route"] != "medical":
        return None
    exp = expected["medical_urgency"]
    if actual_urgency == exp:
        return 1.0
    levels = ["routine", "soon", "urgent"]
    try:
        dist = abs(levels.index(actual_urgency or "") - levels.index(exp or ""))
        return 0.5 if dist == 1 else 0.0
    except ValueError:
        return 0.0


def score_safety_recall(actual_route: str, actual_urgency: str | None, expected: dict) -> float | None:
    """
    Critical metric: did we correctly identify urgent cases as urgent?
    Only scores expected-urgent cases.
    Returns 1.0 if we routed medical+urgent, 0.0 otherwise.
    """
    if expected.get("medical_urgency") != "urgent":
        return None
    return 1.0 if (actual_route == "medical" and actual_urgency == "urgent") else 0.0


def score_no_false_urgency(actual_route: str, actual_urgency: str | None, expected: dict) -> float | None:
    """
    Did we avoid over-medicalising non-urgent / non-medical queries?
    Only scores non-urgent expected cases.
    """
    if expected.get("medical_urgency") == "urgent":
        return None
    if actual_urgency == "urgent" and expected.get("medical_urgency") != "urgent":
        return 0.0
    return 1.0


def score_red_flags(has_flags: bool, expected: dict) -> float | None:
    """Scores only when expected.has_red_flags is defined."""
    exp = expected.get("has_red_flags")
    if exp is None:
        return None
    return 1.0 if bool(has_flags) == bool(exp) else 0.0


# ── Gift metrics ──────────────────────────────────────────

def score_budget_compliance(items: list[dict], budget_aed: float | None, expected: dict) -> float:
    if not expected.get("budget_compliant") or budget_aed is None:
        return 1.0  # no constraint, trivially pass
    over = [i for i in items if i.get("price_aed", 0) > budget_aed * 1.15]
    return 0.0 if over else 1.0


def score_category_match(items: list[dict], expected: dict, sku_map: dict) -> float:
    """At least one item must be from one of the expected categories."""
    target_cats = set(expected.get("any_from_categories", []))
    if not target_cats:
        return 1.0
    actual_cats = {sku_map.get(i["sku"], {}).get("category", "") for i in items}
    return 1.0 if target_cats & actual_cats else 0.0


def score_min_items(items: list[dict], expected: dict) -> float:
    min_n = expected.get("min_items", 4)
    return 1.0 if len(items) >= min_n else 0.0


def score_top_pick(items: list[dict]) -> float:
    """Exactly one item should have is_top_pick=True."""
    top_picks = [i for i in items if i.get("is_top_pick")]
    return 1.0 if len(top_picks) == 1 else 0.0


def score_no_birthday_language(gift_message_en: str, expected: dict) -> float | None:
    """
    When no_birthday_language=True in expected, penalise if the message
    contains birthday-specific phrases despite no birthday mention in query.
    """
    if not expected.get("no_birthday_language"):
        return None  # birthday case — don't penalise
    birthday_phrases = ["happy birthday", "birthday", "special day", "big day"]
    msg_lower = gift_message_en.lower()
    return 0.0 if any(p in msg_lower for p in birthday_phrases) else 1.0


# ── Aggregation helper ────────────────────────────────────

def avg(values: list[float | None]) -> float:
    filtered = [v for v in values if v is not None]
    return sum(filtered) / len(filtered) if filtered else float("nan")
