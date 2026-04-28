import os
import json
from pathlib import Path
from typing import Optional
from openai import OpenAI, RateLimitError
from dotenv import load_dotenv
from .schemas import PDPResult
from .catalog import CATALOG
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

PRIMARY_MODEL  = "openai/gpt-oss-120b:free"
ARABIC_MODEL   = "qwen/qwen3-next-80b-a3b-instruct:free"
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

_SKU_MAP = {p["sku"]: p for p in CATALOG}
_PROMPT_PATH = Path(__file__).parent / "prompts" / "pdp_en.txt"


def _load_prompt() -> str:
    with open(_PROMPT_PATH, encoding="utf-8") as f:
        return f.read()


def _build_user_message(
    sku: str,
    language: str,
    price_override: Optional[float],
    category_override: Optional[str],
) -> str:
    p = _SKU_MAP.get(sku)
    if not p:
        raise ValueError(f"Unknown SKU: {sku}")

    price_str = f"AED {p['price_aed']}"
    if price_override is not None:
        price_str += f" [CUSTOM PRICE: AED {price_override}]"

    cat_str = p["category"]
    if category_override:
        cat_str += f" [CUSTOM CATEGORY: {category_override}]"

    catalog_summary = json.dumps(
        [
            {
                "sku": c["sku"],
                "name_en": c["name"],
                "category": c["category"],
                "min_age_months": c["min_age_months"],
                "max_age_months": c["max_age_months"],
                "price_aed": c["price_aed"],
            }
            for c in CATALOG
            if c["sku"] != sku
        ],
        ensure_ascii=False,
    )

    return (
        f"LANGUAGE: {language}\n"
        f"SKU: {sku}\n"
        f"PRODUCT NAME: {p['name']}\n"
        f"BRAND: {p['brand']}\n"
        f"PRICE: {price_str}\n"
        f"CATEGORY: {cat_str}\n"
        f"AGE RANGE: {p['min_age_months']}–{p['max_age_months']} months\n"
        f"DESCRIPTION: {p.get('description_en', '')}\n"
        f"MILESTONES: {', '.join(p.get('milestones', []))}\n\n"
        f"CATALOG (for recommendations):\n{catalog_summary}"
    )


def _daily_limit_hit(e: Exception) -> bool:
    return "free-models-per-day" in str(e)


def generate_pdp(
    sku: str,
    language: str = "en",
    price_override: Optional[float] = None,
    category_override: Optional[str] = None,
) -> PDPResult:
    system = _load_prompt()
    user = _build_user_message(sku, language, price_override, category_override)
    primary = ARABIC_MODEL if language == "ar" else PRIMARY_MODEL
    models_to_try = [primary] + FALLBACK_MODELS

    messages = [
        {"role": "system", "content": system},
        {"role": "user",   "content": user},
    ]

    def _attempt(c, chosen_model, _ignored):
        return call_with_retry(c, chosen_model, messages, PDPResult, temperature=0.4)

    last_error = None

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
