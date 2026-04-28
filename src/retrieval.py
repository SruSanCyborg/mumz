"""
Catalog retrieval — BM25 over enriched product text + query preprocessing.

Handles "messy data" in two ways:
  1. _enrich(): builds a dense representation per product that fills in missing
     fields, normalises category names, and adds age/synonym keywords so a query
     like "sporty toddler" matches a product tagged "sports_active / 12-36 months".
  2. _expand_query(): appends domain synonyms to the raw query before scoring
     so informal language ("painting stuff", "bike for kid") maps correctly.

Falls back to age/budget-filtered slice of full catalog if rank_bm25 is absent.
"""
from __future__ import annotations

import re
from typing import Optional

from .catalog import CATALOG

try:
    from rank_bm25 import BM25Okapi
    _HAS_BM25 = True
except ImportError:
    _HAS_BM25 = False
    print("[retrieval] rank_bm25 not found — run: pip install rank-bm25")


# ── Tokeniser ────────────────────────────────────────────

def _tok(text: str) -> list[str]:
    return re.findall(r"\b\w+\b", text.lower())


# ── Per-product enriched text ────────────────────────────

_CAT_EXPAND: dict[str, str] = {
    "sports active":  "sports active outdoor energetic run kick bike scooter ball",
    "art creative":   "art creative painting drawing craft colour color brush crayon easel",
    "puzzle":         "puzzle jigsaw matching memory game pieces",
    "feeding":        "feeding bottle eat food solids weaning sippy cup",
    "breastfeeding":  "breastfeeding nursing breast pump lactation",
    "sleep":          "sleep nap bedtime night soothe swaddle",
    "play":           "play toy blocks build stacking",
    "solids":         "solids puree bowl spoon blender first food",
    "teething":       "teething teether chew gum sore",
    "stroller":       "stroller pram pushchair buggy",
    "travel":         "travel car seat road trip",
    "carriers":       "carrier wrap sling babywearing",
    "skincare":       "skincare lotion cream bath wash gentle",
    "diapering":      "diaper nappy change rash",
    "safety":         "safety monitor breathing sensor alarm",
    "postpartum":     "postpartum recovery mum mom postnatal",
    "potty":          "potty toilet training",
}


def _enrich(p: dict) -> str:
    age_min = p.get("min_age_months") or 0
    age_max = p.get("max_age_months") or 60
    age_words = []
    if age_min == 0:
        age_words.append("newborn infant")
    if age_min <= 6:
        age_words.append("baby")
    if age_min <= 18:
        age_words.append("infant")
    if 12 <= age_max:
        age_words.append("toddler")
    if age_max >= 36:
        age_words.append("preschool child kid")

    raw_cat = (p.get("category") or "").replace("_", " ")
    cat_text = _CAT_EXPAND.get(raw_cat, raw_cat)

    parts = [
        p.get("name") or "",
        p.get("name_ar") or "",
        p.get("brand") or "",
        cat_text,
        p.get("description_en") or "",
        p.get("description_ar") or "",
        " ".join(p.get("milestones") or []),
        " ".join(age_words),
        f"age {age_min} to {age_max} months",
        f"price {p.get('price_aed', 0)} aed dirham",
    ]
    return " ".join(filter(None, parts))


# ── Query preprocessing ───────────────────────────────────

_AGE_RULES: list[tuple] = [
    (r"newborn|new[-\s]born",           lambda _: 0),
    (r"(\d+)\s*year[s]?\s*old",         lambda m: int(m.group(1)) * 12),
    (r"(\d+\.?\d*)\s*year[s]?",         lambda m: round(float(m.group(1)) * 12)),
    (r"(\d+)\s*month[s]?\s*old",        lambda m: int(m.group(1))),
    (r"(\d+)\s*month[s]?",              lambda m: int(m.group(1))),
    (r"\binfant\b",                      lambda _: 3),
    (r"\btoddler\b",                     lambda _: 18),
    (r"\bbaby\b",                        lambda _: 6),
]

_BUDGET_RULES = [
    r"(?:under|below|max(?:imum)?|budget|less\s+than|up\s+to|upto|within)\s*(?:aed)?\s*(\d+(?:\.\d+)?)",
    r"(\d+(?:\.\d+)?)\s*(?:aed|dhs?|dirham[s]?)",
    r"(?:aed)\s*(\d+(?:\.\d+)?)",
]

_QUERY_EXPANSIONS: list[tuple[list[str], str]] = [
    (["art", "paint", "draw", "craft", "colour", "color", "brush", "artist", "creative"],
     "art creative painting drawing"),
    (["sport", "active", "outdoor", "energetic", "ball", "bike", "scoot", "run", "kick"],
     "sports active outdoor"),
    (["puzzle", "jigsaw", "match", "memory", "piece"],
     "puzzle jigsaw matching"),
    (["sleep", "nap", "bedtime", "night", "soothe", "swaddle"],
     "sleep"),
    (["feed", "bottle", "solid", "wean", "eat"],
     "feeding solids"),
    (["newborn", "new born", "infant"],
     "newborn infant baby"),
]


def extract_age(text: str) -> Optional[int]:
    t = text.lower()
    for pattern, handler in _AGE_RULES:
        m = re.search(pattern, t)
        if m:
            return max(0, handler(m))
    return None


def extract_budget(text: str) -> Optional[float]:
    for pattern in _BUDGET_RULES:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return float(m.group(1))
    return None


def _expand_query(query: str) -> str:
    q = query.lower()
    additions: list[str] = []
    for keywords, expansion in _QUERY_EXPANSIONS:
        if any(kw in q for kw in keywords):
            additions.append(expansion)
    return query + (" " + " ".join(additions) if additions else "")


# ── Retriever ─────────────────────────────────────────────

class CatalogRetriever:
    """
    BM25-based retrieval over the product catalog.

    Usage:
        hits = retriever.retrieve("art gift for 3 year old", age_months=36, top_k=14)
    """

    def __init__(self, catalog: list[dict]) -> None:
        self.catalog = catalog
        self._texts  = [_enrich(p) for p in catalog]
        if _HAS_BM25:
            self._bm25 = BM25Okapi([_tok(t) for t in self._texts])
        else:
            self._bm25 = None

    def retrieve(
        self,
        query: str,
        age_months: Optional[int] = None,
        budget_aed: Optional[float] = None,
        top_k: int = 14,
    ) -> list[dict]:
        """
        Return ≤ top_k products, hard-filtered by age and budget,
        ranked by BM25 relevance. Auto-extracts age/budget from query
        if not supplied explicitly.
        """
        if age_months is None:
            age_months = extract_age(query)
        if budget_aed is None:
            budget_aed = extract_budget(query)

        # Hard filters
        pool: list[int] = [
            i for i, p in enumerate(self.catalog)
            if (age_months is None
                or p["min_age_months"] <= age_months <= p["max_age_months"])
            and (budget_aed is None
                 or p["price_aed"] <= budget_aed * 1.15)
        ]
        if not pool:
            pool = list(range(len(self.catalog)))  # fallback: no filter

        if self._bm25 is None or len(pool) <= top_k:
            return [self.catalog[i] for i in pool[:top_k]]

        # Re-index pool subset for BM25
        pool_texts = [self._texts[i] for i in pool]
        pool_bm25  = BM25Okapi([_tok(t) for t in pool_texts])
        scores     = pool_bm25.get_scores(_tok(_expand_query(query)))
        ranked     = sorted(zip(scores, pool), reverse=True)
        return [self.catalog[i] for _, i in ranked[:top_k]]


# Module-level singleton — imported by router, gift_finder, pdp_generator
retriever = CatalogRetriever(CATALOG)
