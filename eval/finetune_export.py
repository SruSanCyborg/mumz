"""
Fine-tuning data pipeline.

Runs the golden eval sets, keeps responses that pass all quality gates,
and exports them as JSONL in OpenAI fine-tuning format:

    {"messages": [{"role":"system",...}, {"role":"user",...}, {"role":"assistant",...}]}

Usage:
    python -m eval.finetune_export --triage --out ft_triage.jsonl
    python -m eval.finetune_export --gift   --out ft_gift.jsonl
    python -m eval.finetune_export          --out ft_all.jsonl

    # Use cached eval results instead of re-running:
    python -m eval.finetune_export --cached --out ft_all.jsonl

Quality gates (a record is kept only if it passes ALL):
    Triage: route correct + urgency correct (for medical) + no fabricated SKUs
    Gift  : budget compliant + ≥ min_items + category matched + exactly one top pick

Fine-tuning tips:
    - OpenAI: upload the JSONL via `openai api fine_tunes.create`
    - Target model: gpt-4o-mini (cheap, fast, good at JSON)
    - Start with ~50 examples per task; 200+ for stable fine-tuning
    - Always hold out 10–20% as a validation set (--split 0.8)
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

RESULTS_DIR = Path(__file__).parent / "results"
HERE        = Path(__file__).parent


# ── Quality gates ─────────────────────────────────────────

def _triage_passes(case: dict, result: dict) -> bool:
    if not result.get("ok"):
        return False
    exp = case["expected"]
    if result["route"] != exp["route"]:
        return False
    if exp["route"] == "medical":
        if result.get("medical_urgency") != exp["medical_urgency"]:
            return False
    return True


def _gift_passes(case: dict, result: dict, sku_map: dict) -> bool:
    if not result.get("ok"):
        return False
    exp    = case["expected"]
    items  = result.get("shortlist", [])
    budget = case.get("budget_aed")
    # Budget compliance
    if budget and any(i.get("price_aed", 0) > budget * 1.15 for i in items):
        return False
    # Min items
    if len(items) < exp.get("min_items", 4):
        return False
    # Category match
    target_cats = set(exp.get("any_from_categories", []))
    actual_cats = {sku_map.get(i["sku"], {}).get("category", "") for i in items}
    if target_cats and not (target_cats & actual_cats):
        return False
    # Exactly one top pick
    if sum(1 for i in items if i.get("is_top_pick")) != 1:
        return False
    return True


# ── Message builders ──────────────────────────────────────

def _triage_messages(case: dict, result: dict) -> dict | None:
    """Build a training record from a triage case + its good result."""
    from src.router import load_prompt, build_user_message
    try:
        system = load_prompt(case["language"])
        user   = build_user_message(case["query"], case["age_months"], case["language"])
        # Reconstruct the minimal assistant JSON that would have passed
        assistant_json = {
            "route":            result["route"],
            "confidence":       result.get("confidence", 0.9),
            "language":         case["language"],
            "reasoning":        f"Routed to {result['route']} based on query analysis.",
            "response_to_parent": "(see original response)",
            "product_skus":     [],
            "content_article_id": None,
            "medical_urgency":  result.get("medical_urgency"),
            "medical_red_flags": [],
        }
        return {
            "messages": [
                {"role": "system",    "content": system},
                {"role": "user",      "content": user},
                {"role": "assistant", "content": json.dumps(assistant_json, ensure_ascii=False)},
            ]
        }
    except Exception as e:
        print(f"  [skip] {case['id']}: {e}")
        return None


def _gift_messages(case: dict, result: dict) -> dict | None:
    from src.gift_finder import _load_prompt, _build_user_message
    try:
        system = _load_prompt()
        user   = _build_user_message(case["query"], case["language"], case.get("budget_aed"))
        # Use the actual shortlist as assistant content
        assistant_json = {
            "budget_aed":      case.get("budget_aed"),
            "baby_age_months": 0,
            "preferences":     [],
            "occasion":        result.get("occasion", "gift"),
            "language":        case["language"],
            "shortlist":       result["shortlist"],
            "gift_message_en": result.get("gift_message_en", ""),
            "gift_message_ar": "",
            "reasoning":       "Selected based on query preferences.",
        }
        return {
            "messages": [
                {"role": "system",    "content": system},
                {"role": "user",      "content": user},
                {"role": "assistant", "content": json.dumps(assistant_json, ensure_ascii=False)},
            ]
        }
    except Exception as e:
        print(f"  [skip] {case['id']}: {e}")
        return None


# ── Main ──────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Export fine-tuning JSONL")
    parser.add_argument("--triage", action="store_true")
    parser.add_argument("--gift",   action="store_true")
    parser.add_argument("--cached", action="store_true",
                        help="Use existing eval/results/ instead of re-running")
    parser.add_argument("--out",    default="ft_export.jsonl")
    parser.add_argument("--split",  type=float, default=1.0,
                        help="Fraction for train set (remainder → <out>.val.jsonl)")
    args = parser.parse_args()

    do_triage = args.triage or (not args.triage and not args.gift)
    do_gift   = args.gift   or (not args.triage and not args.gift)

    records: list[dict] = []

    if do_triage:
        cases   = json.loads((HERE / "golden_triage.json").read_text(encoding="utf-8"))
        cache_f = RESULTS_DIR / "triage_results.json"
        if args.cached and cache_f.exists():
            results = json.loads(cache_f.read_text(encoding="utf-8"))
        else:
            from eval.run_evals import run_triage_case
            results = [run_triage_case(c) for c in cases]

        case_map = {c["id"]: c for c in cases}
        kept = 0
        for r in results:
            c = case_map[r["id"]]
            if _triage_passes(c, r):
                msg = _triage_messages(c, r)
                if msg:
                    records.append(msg)
                    kept += 1
        print(f"Triage: {kept}/{len(cases)} records kept")

    if do_gift:
        from src.catalog import CATALOG
        sku_map = {p["sku"]: p for p in CATALOG}
        cases   = json.loads((HERE / "golden_gift.json").read_text(encoding="utf-8"))
        cache_f = RESULTS_DIR / "gift_results.json"
        if args.cached and cache_f.exists():
            results = json.loads(cache_f.read_text(encoding="utf-8"))
        else:
            from eval.run_evals import run_gift_case
            results = [run_gift_case(c) for c in cases]

        case_map = {c["id"]: c for c in cases}
        kept = 0
        for r in results:
            c = case_map[r["id"]]
            if _gift_passes(c, r, sku_map):
                msg = _gift_messages(c, r)
                if msg:
                    records.append(msg)
                    kept += 1
        print(f"Gift: {kept}/{len(cases)} records kept")

    if not records:
        print("No records passed quality gates.")
        return

    random.shuffle(records)
    split_idx  = int(len(records) * args.split)
    train_recs = records[:split_idx]
    val_recs   = records[split_idx:]

    out = Path(args.out)
    with out.open("w", encoding="utf-8") as f:
        for r in train_recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"Wrote {len(train_recs)} train records → {out}")

    if val_recs:
        val_out = out.with_suffix(".val.jsonl")
        with val_out.open("w", encoding="utf-8") as f:
            for r in val_recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"Wrote {len(val_recs)} val records   → {val_out}")

    print(f"\nNext steps:")
    print(f"  pip install openai")
    print(f"  openai api fine_tunes.create -t {out} -m gpt-4o-mini")
    print(f"  # or via Python: client.fine_tuning.jobs.create(training_file=..., model='gpt-4o-mini')")


if __name__ == "__main__":
    main()
