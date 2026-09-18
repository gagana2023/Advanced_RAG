"""Verify the chat backend can actually run this pipeline.

Beyond "does it respond", this checks the two things that break quietly when
swapping OpenAI for a local server:

1. JSON mode — the router, CRAG grader, self-reflection and Text2SQL all
   json.loads() the response. A model that ignores response_format degrades
   every one of those to its except-branch, which looks like bad retrieval
   rather than a bad backend.
2. Context window — Ollama defaults num_ctx to 2048-4096 and silently
   truncates longer prompts, so retrieved chunks vanish before the model
   ever sees them.

    uv run python scripts/check_llm.py
"""

import json
import sys

from app.config import settings
from app.services.llm_service import generate, generate_with_json

failures = 0


def fail(msg: str, *hints: str) -> None:
    global failures
    failures += 1
    print(f"FAIL  {msg}")
    for hint in hints:
        print(f"      {hint}")


def check_plain(model: str) -> None:
    try:
        result = generate(
            system_prompt="You are terse. Answer in one word.",
            user_message="What is the capital of France?",
            model=model,
        )
    except Exception as exc:
        fail(
            f"{model}: chat completion raised {type(exc).__name__}: {exc}",
            f"Backend: {settings.llm_base_url or 'https://api.openai.com/v1'}",
            "If using Ollama: is `ollama serve` running, and has the model been pulled?",
        )
        return

    text = result["text"].strip()
    if not text:
        fail(f"{model}: returned an empty completion")
        return

    usage = result["usage"]
    print(f"ok    {model}: chat -> {text[:40]!r}")
    if usage["total_tokens"] == 0:
        fail(
            f"{model}: reported zero token usage",
            "app/security/token_budget.py charges users by this number; at zero,",
            "the per-user daily budget never depletes and stops being enforced.",
        )
    else:
        print(f"      usage: prompt={usage['prompt_tokens']} completion={usage['completion_tokens']}")


def check_json(model: str) -> None:
    try:
        result = generate_with_json(
            system_prompt="You are a document relevance grader. Respond only with JSON.",
            user_message=(
                'Rate relevance and respond with JSON exactly like '
                '{"relevance_score": 0.9, "relevance_label": "highly_relevant"}. '
                "Question: what is Kubernetes? Document: Kubernetes orchestrates containers."
            ),
            model=model,
        )
    except Exception as exc:
        fail(f"{model}: JSON completion raised {type(exc).__name__}: {exc}")
        return

    try:
        parsed = json.loads(result["text"])
    except ValueError:
        fail(
            f"{model}: JSON mode returned unparseable text: {result['text'][:120]!r}",
            "CRAG grading, intent routing and self-reflection all fall back to",
            "their error branches when this happens. Try a larger instruct model.",
        )
        return

    if not isinstance(parsed, dict):
        fail(f"{model}: JSON mode returned {type(parsed).__name__}, expected an object")
        return
    print(f"ok    {model}: json mode -> {parsed}")


def check_context(model: str) -> None:
    """Detect silent prompt truncation by comparing reported prompt tokens."""
    required = (
        settings.max_input_tokens
        + settings.reserved_context_tokens
        + settings.reserved_output_tokens
    )
    # "token " is ~1 token; pad past the requirement to make truncation visible.
    probe_tokens = required + 500
    filler = "token " * probe_tokens

    try:
        result = generate(
            system_prompt="Reply with the single word: ok",
            user_message=filler + "\nReply with the single word: ok",
            model=model,
        )
    except Exception as exc:
        fail(
            f"{model}: context probe raised {type(exc).__name__}: {exc}",
            f"The pipeline needs ~{required} prompt tokens.",
        )
        return

    reported = result["usage"]["prompt_tokens"]
    if reported == 0:
        print(f"?     {model}: backend reports no prompt tokens; cannot verify context size")
        return

    if reported < required:
        fail(
            f"{model}: prompt truncated to ~{reported} tokens, pipeline needs {required}",
            "Ollama caps num_ctx (default 2048-4096) and drops the overflow silently.",
            "Fix with a Modelfile:  ollama create adv-rag-qwen -f ollama/Modelfile.qwen",
            "then set LLM_MODEL_ANSWER/LLM_MODEL_GRADER to the created model.",
        )
        return

    print(f"ok    {model}: context holds {reported} prompt tokens (need {required})")


def main() -> int:
    backend = settings.llm_base_url or "https://api.openai.com/v1 (OpenAI)"
    print(f"Backend: {backend}")
    print(f"Answer:  {settings.llm_model_answer}")
    print(f"Grader:  {settings.llm_model_grader}")
    print(f"Text2SQL:{settings.text2sql_model}")
    print(f"Judge:   {settings.eval_judge_model}  (eval only, pinned separately)\n")

    models = list(
        dict.fromkeys([settings.llm_model_answer, settings.llm_model_grader, settings.text2sql_model])
    )

    for model in models:
        check_plain(model)
    print()
    for model in models:
        check_json(model)
    print()
    check_context(settings.llm_model_answer)

    print()
    if failures:
        print(f"{failures} check(s) failed.")
        return 1
    print("Chat backend is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
