import os
import json
from pathlib import Path
from typing import Optional
from openai import OpenAI, RateLimitError
from dotenv import load_dotenv
from pydantic import ValidationError
from .schemas import GiftFinderResult
from .catalog import CATALOG
from .retrieval import retriever
from .retry import call_with_retry

load_dotenv()

_or_client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.getenv("OPENROUTER_API_KEY"),
    timeout=45.0,
)
_groq_client = OpenAI(
    base_url="https://api.groq.com/openai/v1",
    api_key=os.getenv("GROQ_API_KEY"),
    timeout=45.0,
)

PRIMARY_MODEL = "openai/gpt-oss-120b:free"
ARABIC_MODEL  = "qwen/qwen3-next-80b-a3b-instruct:free"
FALLBACK_MODELS = [
    "nvidia/nemotron-3-super-120b-a12b:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
    "minimax/minimax-m2.5:free",
    "nousresearch/hermes-3-llama-3.1-405b:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "google/gemma-3-27b-it:free",
    "z-ai/glm-4.5-air:free",
]
NO_JSON_MODE = {
    "openai/gpt-oss-120b:free",
    "openai/gpt-oss-20b:free",
    "nvidia/nemotron-3-super-120b-a12b:free",
    "nvidia/nemotron-3-nano-30b-a3b:free",
}
GROQ_MODELS = [
    "llama-3.1-8b-instant",
    "llama-3.3-70b-versatile",
    "llama-3.1-70b-versatile",
]


def _daily_limit_hit(e: Exception) -> bool:
    return "free-models-per-day" in str(e)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "gift_en.txt"


def _load_prompt() -> str:
    with open(_PROMPT_PATH, encoding="utf-8") as f:
        return f.read()


def _build_user_message(
    query: str,
    language: str,
    budget_aed: "Optional[float]" = None,
    category: "Optional[str]" = None,
) -> str:
    # RAG: retrieve relevant products. Budget and age extracted automatically
    # from query text if not supplied; BM25 ranks by semantic match.
    age_hint = None
    import re
    m = re.search(r"(\d+)\s*month", query, re.I)
    if m:
        age_hint = int(m.group(1))
    else:
        m = re.search(r"(\d+\.?\d*)\s*year", query, re.I)
        if m:
            age_hint = round(float(m.group(1)) * 12)
    hits = retriever.retrieve(query, age_months=age_hint, budget_aed=budget_aed, top_k=18)
    catalog_summary = json.dumps(
        [
            {
                "sku": p["sku"],
                "name_en": p["name"],
                "name_ar": p.get("name_ar", ""),
                "brand": p["brand"],
                "price_aed": p["price_aed"],
                "category": p["category"],
                "min_age_months": p["min_age_months"],
                "max_age_months": p["max_age_months"],
                "description_en": p["description_en"],
                "description_ar": p.get("description_ar", ""),
            }
            for p in hits
        ],
        ensure_ascii=False,
    )
    header = f"LANGUAGE: {language}\n"
    if budget_aed:
        header += f"BUDGET: AED {budget_aed}\n"
    if category:
        header += f"CATEGORY FILTER: only recommend '{category}' products\n"
    return header + f"GIFT QUERY: {query}\n\nCATALOG:\n{catalog_summary}"


def find_gift(
    query: str,
    language: str = "en",
    budget_aed: "Optional[float]" = None,
    category: "Optional[str]" = None,
) -> GiftFinderResult:
    system = _load_prompt()
    user = _build_user_message(query, language, budget_aed, category)
    primary = ARABIC_MODEL if language == "ar" else PRIMARY_MODEL
    models_to_try = [primary] + FALLBACK_MODELS

    messages = [
        {"role": "system", "content": system},
        {"role": "user",   "content": user},
    ]

    def _attempt(c, chosen_model, _ignored):
        return call_with_retry(c, chosen_model, messages, GiftFinderResult, temperature=0.4)

    last_error = None

    # ── OpenRouter first ────────────────────────────────────
    for chosen_model in models_to_try:
        try:
            return _attempt(_or_client, chosen_model, NO_JSON_MODE)
        except RateLimitError as e:
            last_error = e
            if _daily_limit_hit(e):
                print("OpenRouter daily limit hit — switching to Groq…")
                break
            print(f"Rate limited on {chosen_model}, trying next…")
        except Exception as e:
            last_error = e
            print(f"Error on {chosen_model}: {type(e).__name__}, trying next…")

    # ── Groq fallback ───────────────────────────────────────
    for chosen_model in GROQ_MODELS:
        try:
            return _attempt(_groq_client, chosen_model, set())
        except RateLimitError as e:
            last_error = e
            print(f"Groq rate limited on {chosen_model}, trying next…")
        except Exception as e:
            last_error = e
            print(f"Groq error on {chosen_model}: {type(e).__name__}, trying next…")

    raise RuntimeError(f"All models exhausted. Last error: {last_error}")
