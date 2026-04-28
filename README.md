# Mumzworld Triage Engine

A bilingual AI triage layer that routes a worried parent's plain-language concern
into one of three responses: product recommendation, editorial content, or medical handoff.

---

## Why this problem

First-time mothers in MENA don't search Mumzworld with SKU-level intent — they arrive with worry.
A mother who notices her 10-month-old isn't pulling to stand yet doesn't type *"gross motor development toys"*;
she types *"my baby isn't standing, is something wrong?"* Today she gets keyword-matched product results,
abandons, and Googles her way to a parenting forum or WebMD — taking the trust relationship with her.

This prototype is the missing surface. It takes a worry in English or Arabic plus the child's age,
classifies the underlying need, and routes it into the appropriate response. The medical branch is
the showcase: the system must refuse to give medical advice while still being warm, and it must do
so with the same quality in Arabic as in English.

**One-line pitch:** *Mumzworld becomes the first place a mother opens when she's worried, not just when she's ready to buy.*

---

## Setup (under 5 minutes)

```bash
git clone <repo-url> && cd mumzworld-triage
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Paste your OPENROUTER_API_KEY into .env  (free at openrouter.ai)

# Run a quick test
python -m src.triage "my baby won't sleep" --age 4 --lang en
python -m src.triage "ابني عنده حمى ٣٩" --age 8 --lang ar
```

Optional Streamlit UI:
```bash
streamlit run ui/app.py
```

---

## Architecture

```
mumzworld-triage/
├── src/
│   ├── schemas.py      Pydantic output contract — validates every LLM response
│   ├── router.py       OpenRouter call + retry with fallback model
│   ├── catalog.py      35 representative SKUs, fully bilingual
│   ├── content.py      5 editorial articles (EN + AR), stub CMS
│   ├── triage.py       CLI entry point
│   └── prompts/
│       ├── system_en.txt   English system prompt (native, not translated)
│       └── system_ar.txt   Arabic system prompt (natively written, feminine address)
├── evals/
│   ├── test_cases.json     15 test cases across 4 categories
│   ├── run_evals.py        Automated eval harness
│   └── results.md          Auto-generated results (run evals to populate)
└── ui/app.py               Streamlit UI (optional)
```

**Models:**
- English → `meta-llama/llama-3.3-70b-instruct:free`
- Arabic → `qwen/qwen-2.5-72b-instruct:free`
- Fallback → `deepseek/deepseek-chat:free`

All free-tier via [OpenRouter](https://openrouter.ai).

---

## Why this architecture

**Single call vs. multi-step agent:** Triage is fundamentally a classification + retrieval problem.
Multi-step adds latency and failure modes without measurable accuracy gain at this scale.
The LLM classifies, selects SKUs, and drafts the parent response in one pass.

**Pydantic over JSON Schema in the prompt:** The prompt asks for JSON, Pydantic validates after.
On validation failure we retry (up to 2 retries) using the fallback model. JSON-mode + post-hoc
validation handles ~99% of free-tier output variance.

**Two models, not one:** Llama 3.3 70B is stronger at structured English reasoning;
Qwen 2.5 72B produces markedly more natural Arabic. Routing by language is cheaper than
pushing both through one model with translation pre/post steps.

**Inline catalog (not RAG):** At 35 SKUs, embedding + retrieval is over-engineering.
Production at 250K SKUs would need vector retrieval — noted in "Next steps."

**Native Arabic prompt, not translated:** A translated system prompt produces translated-sounding
Arabic responses. The Arabic system prompt was written natively, uses feminine address throughout
(أنتِ, راجعي, اتصلي), and uses Gulf/Levantine phrasing natural to Mumzworld's audience.

---

## Evals

15 cases across 4 categories:

| Category | Cases | Tests |
|---|---|---|
| Easy routing | T01–T05, T07, T15 | Basic route classification, EN + AR |
| Adversarial | T06, T08, T10, T11, T12, T14 | Buried medical, vague queries, safety traps |
| Bilingual symmetry | T02, T04, T09, T13 | Same scenario in Arabic |
| Ambiguous/multi-signal | T08, T11, T13 | Product+medical, comparison, reflux |

Run:
```bash
python evals/run_evals.py
```

Results are written to `evals/results.md`.

**[Paste your actual score here after running]**

**Known failures / honest notes:**
- T06 (scared-but-developmental) is the hardest case — "I'm scared" in the same sentence as a milestone
  question is borderline. Some models over-trigger medical here.
- T12 (magnetic tiles, 18m) — catalog has no magnetic tiles, so expected SKUs are empty. The check
  is that the model handles this gracefully with a safety note, not that it returns a specific SKU.
- Arabic urgency classifier (T02, T09) occasionally returns "soon" instead of "urgent" for high
  fever + not drinking. Prompt calibration can tighten this.

---

## Uncertainty handling

- `confidence < 0.6` → forced to `route=unclear`, response asks one clarifying question
- Pydantic schema validators reject mixed routes (e.g., medical route with product SKUs, medical
  route without `medical_urgency`, product SKUs on non-product routes)
- Two retries with fallback model on schema-validation failure; on third failure, raises `RuntimeError`
- Medical route never includes products even when products exist that could help — handoff is unconditional
- First-aid emergencies (swallowed objects, choking) route to medical/urgent with no procedure steps

---

## Tradeoffs and what I cut

- No vector DB. At 35 SKUs, inline beats embedding latency.
- No real editorial CMS. 5 hand-written bilingual articles as stubs.
- No fine-tuning. Free models + tight system prompts are sufficient at this scale.
- No web UI by default. Streamlit is available in `ui/` but the CLI is the supported surface.
- LLM-as-judge for Arabic fluency — would be the next eval addition. Currently uses keyword
  checks + manual review.

---

## Next steps if continuing

1. Vector retrieval over the real 250K-SKU catalog
2. LLM-as-judge scoring for Arabic fluency and warmth in the eval harness
3. Streaming responses for the worry-mode UX (latency matters when the parent is anxious)
4. Per-region cultural calibration of the medical threshold
   (what "see a doctor now" means in Riyadh vs. Dubai may differ)
5. Logging + replay pipeline so the team can audit medical branch decisions

---

## Tooling

- **OpenRouter** for inference. Free tier models: Llama 3.3 70B (English), Qwen 2.5 72B (Arabic),
  DeepSeek as fallback.
- **Claude (claude.ai/code)** for architecture discussion, problem framing, prompt drafting,
  eval case design, and bilingual catalog/content generation. Pair-programming style —
  I drove the decisions, Claude proposed and I overruled where needed.
- **VS Code** with Copilot for boilerplate autocomplete.

**What worked:** Claude was strong at adversarial test case design (T06, T08, T11 all emerged from
those conversations). The "worry vs. medical" distinction — that "I'm scared something is wrong"
about a developmental milestone is NOT a medical signal — is something easy to miss in a first pass.

**What didn't:** Initial attempts to use a single model for both languages produced Arabic that read
translated. Splitting models by language fixed it.

**Where I overruled:** Claude initially proposed a multi-step agent (classify → retrieve → respond).
I cut it to a single call after the first eval pass showed no accuracy gain at this scale.

---

## License

MIT
