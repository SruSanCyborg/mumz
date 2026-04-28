"""
call_with_retry — structured output with validation-error feedback.

Standard LLM call fails silently: the model returns malformed JSON or a Pydantic
schema violation, the caller crashes, and no information goes back to the model.

This module injects the exact validation error back into the conversation as a
correction turn and retries, giving the model a second (and optionally third)
chance to fix its own mistake. In practice this recovers ~80% of validation
failures without touching a new model or prompt.
"""
from __future__ import annotations

import json
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError
from openai import OpenAI

T = TypeVar("T", bound=BaseModel)

# Models that crash or behave badly with response_format={"type":"json_object"}
NO_JSON_MODE: frozenset[str] = frozenset({
    "openai/gpt-oss-120b:free",
    "openai/gpt-oss-20b:free",
    "nvidia/nemotron-3-super-120b-a12b:free",
    "nvidia/nemotron-3-nano-30b-a3b:free",
})


def _strip_fences(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return raw.strip()


def call_with_retry(
    client: OpenAI,
    model: str,
    messages: list[dict],
    schema_cls: Type[T],
    temperature: float = 0.4,
    max_retries: int = 2,
) -> T:
    """
    Call `model`, parse the response as `schema_cls`.

    On JSON decode error or Pydantic ValidationError the exact error is appended
    as a correction turn and the model is asked to fix it — up to `max_retries`
    additional attempts. Raises the last error if all retries fail.
    """
    use_json = model not in NO_JSON_MODE
    msgs = list(messages)

    for attempt in range(max_retries + 1):
        kwargs: dict = dict(model=model, messages=msgs, temperature=temperature)
        if use_json:
            kwargs["response_format"] = {"type": "json_object"}

        resp = client.chat.completions.create(**kwargs)
        raw  = resp.choices[0].message.content or ""

        try:
            data = json.loads(_strip_fences(raw))
            return schema_cls(**data)
        except (json.JSONDecodeError, ValidationError) as exc:
            if attempt == max_retries:
                raise
            print(f"[retry] attempt {attempt + 1} failed ({type(exc).__name__}), retrying…")
            msgs = msgs + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        f"Your response failed validation:\n\n{exc}\n\n"
                        "Return ONLY valid JSON that corrects every error above. "
                        "Do not explain — just output the fixed JSON."
                    ),
                },
            ]
    raise RuntimeError("unreachable")
