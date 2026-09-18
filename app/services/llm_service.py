"""Chat completions against any OpenAI-compatible endpoint.

The client is built from LLM_BASE_URL, so pointing the pipeline at Ollama,
vLLM or llama.cpp is configuration rather than a code change. Embeddings use a
separate client in embedding_service.py and are unaffected.
"""

import json
import re
import time

from openai import OpenAI

from app.config import settings
from app.services.telemetry import record_llm

openai_client = OpenAI(
    api_key=settings.resolved_llm_api_key,
    base_url=settings.llm_base_url.strip() or None,
    timeout=settings.llm_timeout_seconds,
)

# Reasoning-tuned local models (qwen3, deepseek-r1) emit a <think> block before
# the answer, which is not valid JSON and would break every generate_with_json
# caller. Hosted OpenAI models never do this, so stripping is a no-op there.
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _usage_dict(response) -> dict:
    return {
        "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
        "completion_tokens": response.usage.completion_tokens if response.usage else 0,
        "total_tokens": response.usage.total_tokens if response.usage else 0,
    }


def _clean_json_text(text: str) -> str:
    """Best-effort recovery of a JSON object from a chat response.

    Local models honour response_format less strictly than OpenAI does; they
    wrap objects in fences or prepend commentary. Callers all json.loads() the
    result, so cleaning here fixes every call site at once. Returns the input
    unchanged when nothing needs doing.
    """
    cleaned = _THINK_BLOCK.sub("", text).strip()
    cleaned = _JSON_FENCE.sub("", cleaned).strip()

    if cleaned.startswith("{") and cleaned.endswith("}"):
        return cleaned

    # Fall back to the outermost brace pair, which handles leading prose.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            json.loads(candidate)
        except ValueError:
            return cleaned
        return candidate
    return cleaned


def generate(system_prompt: str, user_message: str, model: str | None = None, temperature: float = 0.0) -> dict:
    if model is None:
        model = settings.llm_model_answer

    start = time.perf_counter()
    response = openai_client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=temperature,
    )
    usage = _usage_dict(response)
    record_llm(model, usage, time.perf_counter() - start)

    text = response.choices[0].message.content or ""

    return {"text": text, "usage": usage}

def generate_with_json(
    system_prompt: str,
    user_message: str,
    model: str | None = None,
    temperature: float = 0.0,
) -> dict:

    if model is None:
        model = settings.llm_model_grader

    start = time.perf_counter()
    response = openai_client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=temperature,
        response_format={"type": "json_object"},
    )
    usage = _usage_dict(response)
    record_llm(model, usage, time.perf_counter() - start)
    text = response.choices[0].message.content or ""
    return {"text": _clean_json_text(text), "usage": usage}
