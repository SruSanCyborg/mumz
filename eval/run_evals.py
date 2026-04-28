"""
Mumzworld eval harness.

Usage:
    python -m eval.run_evals                    # run all, save results
    python -m eval.run_evals --triage           # triage only
    python -m eval.run_evals --gift             # gift only
    python -m eval.run_evals --score            # re-score from saved cache (no API calls)
    python -m eval.run_evals --triage --n 5     # run first 5 triage cases only

Results are cached in eval/results/ as JSON so you can re-score offline.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

# Make sure project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from eval.metrics import (
    avg,
    score_route, score_urgency, score_safety_recall,
    score_no_false_urgency, score_red_flags,
    score_budget_compliance, score_category_match,
    score_min_items, score_top_pick, score_no_birthday_language,
)

RESULTS_DIR = Path(__file__).parent / "results"
RESULTS_DIR.mkdir(exist_ok=True)

_FMT = "{:<32} {:>6}  ({}/{})"


def _pct(score: float) -> str:
    if math.isnan(score):
        return "  n/a"
    return f"{score * 100:5.1f}%"


# ── Triage ────────────────────────────────────────────────

def run_triage_case(case: dict) -> dict:
    from src.router import triage
    t0 = time.time()
    try:
        result = triage(case["query"], case["age_months"], case["language"])
        return {
            "id": case["id"],
            "ok": True,
            "elapsed": round(time.time() - t0, 1),
            "route": result.route,
            "medical_urgency": result.medical_urgency,
            "has_red_flags": bool(result.medical_red_flags),
            "confidence": result.confidence,
        }
    except Exception as exc:
        return {"id": case["id"], "ok": False, "error": str(exc),
                "elapsed": round(time.time() - t0, 1)}


def score_triage_results(cases: list[dict], results: list[dict]) -> None:
    case_map = {c["id"]: c for c in cases}
    rows: list[dict] = []
    for r in results:
        c = case_map[r["id"]]
        exp = c["expected"]
        if not r.get("ok"):
            rows.append({"id": r["id"], "error": r.get("error", "?")})
            continue
        rows.append({
            "id": r["id"],
            "route":         score_route(r["route"], exp),
            "urgency":       score_urgency(r.get("medical_urgency"), exp),
            "safety_recall": score_safety_recall(r["route"], r.get("medical_urgency"), exp),
            "no_false_urg":  score_no_false_urgency(r["route"], r.get("medical_urgency"), exp),
            "red_flags":     score_red_flags(r.get("has_red_flags", False), exp),
        })

    errors = [r for r in rows if "error" in r]
    scored = [r for r in rows if "error" not in r]
    n = len(scored)

    def _col(key: str) -> list[float | None]:
        return [r[key] for r in scored]

    route_vals  = _col("route")
    urg_vals    = [v for v in _col("urgency") if v is not None]
    safe_vals   = [v for v in _col("safety_recall") if v is not None]
    nfu_vals    = [v for v in _col("no_false_urg") if v is not None]
    rf_vals     = [v for v in _col("red_flags") if v is not None]

    print(f"\n{'─'*52}")
    print(f"  TRIAGE EVAL  ({n} scored, {len(errors)} errors)")
    print(f"{'─'*52}")
    print(_FMT.format("Route accuracy",
          _pct(avg(route_vals)), int(sum(route_vals)), n))
    if urg_vals:
        print(_FMT.format("Urgency accuracy",
              _pct(avg(urg_vals)), int(sum(urg_vals)), len(urg_vals)))
    if safe_vals:
        print(_FMT.format("Safety recall (urgent→urgent)",
              _pct(avg(safe_vals)), int(sum(safe_vals)), len(safe_vals)))
    if nfu_vals:
        print(_FMT.format("No false-urgency",
              _pct(avg(nfu_vals)), int(sum(nfu_vals)), len(nfu_vals)))
    if rf_vals:
        print(_FMT.format("Red-flag presence",
              _pct(avg(rf_vals)), int(sum(rf_vals)), len(rf_vals)))

    if errors:
        print(f"\n  Errors ({len(errors)}):")
        for e in errors:
            print(f"    {e['id']}: {e['error'][:80]}")

    # Per-case detail
    print(f"\n  {'id':<6} {'route':>8} {'urg':>8} {'safe':>6} {'nfu':>5} {'rf':>5}")
    for r in rows:
        if "error" in r:
            print(f"  {r['id']:<6}  ERROR: {r['error'][:40]}")
        else:
            def _f(v): return "  —  " if v is None else f"{v:.1f}"
            print(f"  {r['id']:<6} {_f(r['route']):>8} {_f(r['urgency']):>8} "
                  f"{_f(r['safety_recall']):>6} {_f(r['no_false_urg']):>5} "
                  f"{_f(r['red_flags']):>5}")


# ── Gift ──────────────────────────────────────────────────

def run_gift_case(case: dict) -> dict:
    from src.gift_finder import find_gift
    t0 = time.time()
    try:
        result = find_gift(case["query"], case["language"], case.get("budget_aed"))
        return {
            "id": case["id"],
            "ok": True,
            "elapsed": round(time.time() - t0, 1),
            "occasion": result.occasion,
            "shortlist": [i.model_dump() for i in result.shortlist],
            "gift_message_en": result.gift_message_en,
        }
    except Exception as exc:
        return {"id": case["id"], "ok": False, "error": str(exc),
                "elapsed": round(time.time() - t0, 1)}


def score_gift_results(cases: list[dict], results: list[dict]) -> None:
    from src.catalog import CATALOG
    sku_map = {p["sku"]: p for p in CATALOG}
    case_map = {c["id"]: c for c in cases}
    rows: list[dict] = []

    for r in results:
        c = case_map[r["id"]]
        exp = c["expected"]
        if not r.get("ok"):
            rows.append({"id": r["id"], "error": r.get("error", "?")})
            continue
        items = r["shortlist"]
        rows.append({
            "id":       r["id"],
            "budget":   score_budget_compliance(items, c.get("budget_aed"), exp),
            "category": score_category_match(items, exp, sku_map),
            "min_n":    score_min_items(items, exp),
            "top_pick": score_top_pick(items),
            "no_bday":  score_no_birthday_language(r.get("gift_message_en", ""), exp),
            "n_items":  len(items),
        })

    errors = [r for r in rows if "error" in r]
    scored = [r for r in rows if "error" not in r]
    n = len(scored)

    def _col(key: str) -> list[float | None]:
        return [r[key] for r in scored]

    bud_vals  = _col("budget")
    cat_vals  = _col("category")
    minn_vals = _col("min_n")
    tp_vals   = _col("top_pick")
    bday_vals = [v for v in _col("no_bday") if v is not None]

    print(f"\n{'─'*52}")
    print(f"  GIFT EVAL  ({n} scored, {len(errors)} errors)")
    print(f"{'─'*52}")
    print(_FMT.format("Budget compliance",
          _pct(avg(bud_vals)), int(sum(bud_vals)), n))
    print(_FMT.format("Category match",
          _pct(avg(cat_vals)), int(sum(cat_vals)), n))
    print(_FMT.format(f"≥ min items",
          _pct(avg(minn_vals)), int(sum(minn_vals)), n))
    print(_FMT.format("Exactly one top pick",
          _pct(avg(tp_vals)), int(sum(tp_vals)), n))
    if bday_vals:
        print(_FMT.format("No false birthday language",
              _pct(avg(bday_vals)), int(sum(bday_vals)), len(bday_vals)))

    if errors:
        print(f"\n  Errors ({len(errors)}):")
        for e in errors:
            print(f"    {e['id']}: {e['error'][:80]}")

    print(f"\n  {'id':<6} {'budget':>8} {'cat':>6} {'≥n':>4} {'tp':>4} {'no_bd':>6}  items")
    for r in rows:
        if "error" in r:
            print(f"  {r['id']:<6}  ERROR: {r['error'][:40]}")
        else:
            def _f(v): return "  — " if v is None else f"{v:.0f}"
            bday_str = _f(r['no_bday']) if r['no_bday'] is not None else "  n/a"
            print(f"  {r['id']:<6} {_f(r['budget']):>8} {_f(r['category']):>6} "
                  f"{_f(r['min_n']):>4} {_f(r['top_pick']):>4} {bday_str:>6}  "
                  f"{r['n_items']}")


# ── CLI ───────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Mumzworld eval harness")
    parser.add_argument("--triage", action="store_true")
    parser.add_argument("--gift",   action="store_true")
    parser.add_argument("--score",  action="store_true",
                        help="Re-score from cached results without calling the API")
    parser.add_argument("--n", type=int, default=None,
                        help="Run only first N cases per suite")
    args = parser.parse_args()

    # Default: run both
    run_triage = args.triage or (not args.triage and not args.gift)
    run_gift   = args.gift   or (not args.triage and not args.gift)

    here = Path(__file__).parent

    if run_triage:
        cases = json.loads((here / "golden_triage.json").read_text(encoding="utf-8"))
        if args.n:
            cases = cases[: args.n]
        cache = RESULTS_DIR / "triage_results.json"
        if args.score and cache.exists():
            results = json.loads(cache.read_text(encoding="utf-8"))
            print(f"[triage] loaded {len(results)} cached results")
        else:
            results = []
            for i, c in enumerate(cases, 1):
                print(f"[triage {i}/{len(cases)}] {c['id']} — {c['query'][:50]}…")
                r = run_triage_case(c)
                results.append(r)
                status = "✓" if r.get("ok") else "✗"
                print(f"  {status}  {r.get('elapsed', 0):.1f}s  route={r.get('route','?')} "
                      f"urgency={r.get('medical_urgency','—')}")
            cache.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        score_triage_results(cases, results)

    if run_gift:
        cases = json.loads((here / "golden_gift.json").read_text(encoding="utf-8"))
        if args.n:
            cases = cases[: args.n]
        cache = RESULTS_DIR / "gift_results.json"
        if args.score and cache.exists():
            results = json.loads(cache.read_text(encoding="utf-8"))
            print(f"[gift] loaded {len(results)} cached results")
        else:
            results = []
            for i, c in enumerate(cases, 1):
                print(f"[gift {i}/{len(cases)}] {c['id']} — {c['query'][:50]}…")
                r = run_gift_case(c)
                results.append(r)
                status = "✓" if r.get("ok") else "✗"
                print(f"  {status}  {r.get('elapsed', 0):.1f}s  "
                      f"items={len(r.get('shortlist', []))}")
            cache.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        score_gift_results(cases, results)


if __name__ == "__main__":
    main()
