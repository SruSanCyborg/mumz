import os
import json
from pathlib import Path
from openai import OpenAI, RateLimitError
from dotenv import load_dotenv
from pydantic import ValidationError
from .schemas import TriageResult
from .catalog import CATALOG
from .content import ARTICLES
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
    "llama-3.1-8b-instant",       # fastest — try first
    "llama-3.3-70b-versatile",
    "llama-3.1-70b-versatile",
]


def _daily_limit_hit(e: Exception) -> bool:
    return "free-models-per-day" in str(e)

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def load_prompt(language: str) -> str:
    path = _PROMPTS_DIR / f"system_{language}.txt"
    with open(path, encoding="utf-8") as f:
        return f.read()


def build_user_message(query: str, age_months: int, language: str) -> str:
    # RAG: retrieve the most relevant products instead of dumping the full catalog.
    # Age filter + BM25 over enriched text → typically 10-14 items vs 48.
    hits = retriever.retrieve(query, age_months=age_months, top_k=14)
    catalog_summary = json.dumps(
        [
            {
                "sku": p["sku"],
                "name_en": p["name"],
                "name_ar": p.get("name_ar", ""),
                "brand": p["brand"],
                "price_aed": p["price_aed"],
                "min_age_months": p["min_age_months"],
                "max_age_months": p["max_age_months"],
                "milestones": p["milestones"],
            }
            for p in hits
        ],
        ensure_ascii=False,
    )
    articles_summary = json.dumps(
        [
            {
                "id": a["id"],
                "title_en": a["title_en"],
                "title_ar": a["title_ar"],
                "topics": a["topics"],
                "age_range_months": a["age_range_months"],
            }
            for a in ARTICLES
        ],
        ensure_ascii=False,
    )
    return (
        f"CHILD AGE: {age_months} months\n"
        f"LANGUAGE: {language}\n"
        f"PARENT'S QUERY: {query}\n\n"
        f"CATALOG:\n{catalog_summary}\n\n"
        f"CONTENT LIBRARY:\n{articles_summary}"
    )


def triage(
    query: str,
    age_months: int,
    language: str = "en",
) -> TriageResult:
    """Main entry point. Returns a validated TriageResult or raises after retries exhausted."""
    model = ARABIC_MODEL if language == "ar" else PRIMARY_MODEL
    system = load_prompt(language)
    user = build_user_message(query, age_months, language)

    # Model rotation: primary first, then each fallback in order
    models_to_try = [model] + FALLBACK_MODELS

    messages = [
        {"role": "system", "content": system},
        {"role": "user",   "content": user},
    ]

    def _attempt(c, chosen_model, _ignored):
        return call_with_retry(c, chosen_model, messages, TriageResult, temperature=0.3)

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
