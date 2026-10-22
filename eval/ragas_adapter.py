from __future__ import annotations

import asyncio
import math
import os
import sys
from dataclasses import dataclass

from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from ragas import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper, llm_factory
from ragas.metrics import (
    answer_relevancy,
    context_precision,
    context_recall,
    faithfulness,
)

from app.config import settings

METRICS = [
    faithfulness,
    context_precision,
    context_recall,
    answer_relevancy,
]

# Single source of truth for how long the judge is allowed to take per call.
# Used for both the httpx-level client timeout (_get_ragas_llm) and the
# asyncio.wait_for wrapping each metric call (_score_one_sync) so the two
# can't disagree -- they used to (a client timeout of settings.
# llm_timeout_seconds, 300s, silently racing Ragas's old RunConfig timeout of
# 600s; the shorter one always won).
_JUDGE_TIMEOUT_SECONDS = 900


@dataclass(frozen=True)
class JudgeConfig:
    """The measuring instrument: grading LLM + embeddings for answer_relevancy.

    Held separate from the app's own models so a backend swap in the system
    under test does not move the scale it is measured on. scripts/
    calibrate_judge.py scores one set of answers under two of these to
    quantify the offset between them.
    """

    model: str
    embedding_model: str
    base_url: str = ""
    api_key: str = ""
    label: str = ""

    @property
    def name(self) -> str:
        return self.label or f"{self.model} @ {self.base_url or 'openai'}"


def judge_from_settings() -> JudgeConfig:
    return JudgeConfig(
        model=settings.eval_judge_model,
        embedding_model=settings.eval_judge_embedding_model,
        base_url=settings.eval_judge_base_url,
        api_key=settings.resolved_eval_judge_api_key,
        label="configured",
    )


def _get_ragas_llm(judge: JudgeConfig):
    """Create the Ragas judge LLM.

    Pinned to the judge config rather than the app's grader model. The judge is
    the measuring instrument; if it moved with the system under test, scores
    from before and after a backend swap would not be comparable.
    """
    if not judge.base_url:
        os.environ.setdefault("OPENAI_API_KEY", judge.api_key or settings.openai_api_key)
        return llm_factory(judge.model)

    return LangchainLLMWrapper(
        ChatOpenAI(
            model=judge.model,
            base_url=judge.base_url,
            api_key=judge.api_key or "not-needed",
            temperature=0.0,
            # Deliberately NOT settings.llm_timeout_seconds -- that is the
            # app's answer-model timeout (300s) and is unrelated to how long
            # the judge is allowed to take. With both this client-level
            # timeout and RunConfig's timeout in play, whichever is shorter
            # fires first; at 300s vs RunConfig's 600s the client always won,
            # so RunConfig's timeout was never actually the operative one.
            # Matching them here means one number controls judge patience.
            timeout=_JUDGE_TIMEOUT_SECONDS,
        )
    )


def _get_ragas_embeddings(judge: JudgeConfig):
    """Create the Ragas judge embeddings.

    answer_relevancy scores with these, so they are part of the measuring
    instrument and are pinned to the judge config rather than the app's
    EMBEDDING_MODEL.
    """
    kwargs: dict = {
        "model": judge.embedding_model,
        "api_key": judge.api_key or settings.openai_api_key or "not-needed",
    }
    if judge.base_url:
        kwargs["base_url"] = judge.base_url
        # LangChain pre-chunks with tiktoken against OpenAI's context table and
        # requests base64 vectors; neither survives a non-OpenAI server.
        kwargs["check_embedding_ctx_length"] = False

    return LangchainEmbeddingsWrapper(OpenAIEmbeddings(**kwargs))


def _to_sample(row: dict) -> SingleTurnSample:
    return SingleTurnSample(
        user_input=row["question"],
        response=row["answer"],
        retrieved_contexts=row["contexts"],
        reference=row["ground_truth"],
    )


# Ragas's own evaluate()/Executor path (asyncio.Semaphore-gated tasks under a
# process-wide nest_asyncio patch) was the original design here, and its
# RunConfig.max_workers is where two earlier fixes lived: default 16
# concurrent judge calls queue behind each other against a single local Ollama
# instance and blow the timeout before generating a token (fixed by
# max_workers=2), and context_precision's internal per-context fan-out still
# overloaded it at max_workers=2 (fixed by max_workers=1, full serialization).
#
# A third failure mode showed up later at larger scale (166 goldens, a 14B
# judge) that neither fix touches: evaluate() itself wedged -- zero CPU in the
# eval process, zero CPU in the Ollama server, zero open sockets between them,
# on a fresh process within minutes of starting, before any per-call timeout
# had even elapsed. A direct single_turn_ascore() call in a hand-rolled
# asyncio.run() -- bypassing Executor and nest_asyncio entirely -- reproduced
# reliably every time this was tried in isolation, while evaluate() wedged
# reliably every time it was tried at any real scale. That points at Ragas's
# own orchestration (Executor + nest_asyncio's event-loop patching), not the
# LLM call itself, so scoring here calls each metric directly instead of going
# through evaluate(). This trades Ragas's built-in batching/progress-bar
# machinery for a plain sequential loop with an explicit per-call timeout,
# which is strictly what full serialization (max_workers=1) was already
# forcing evaluate() to do, just without whatever in its internals wedges.
def _score_one_sync(sample: SingleTurnSample, judge: JudgeConfig) -> dict:
    llm = _get_ragas_llm(judge)
    embeddings = _get_ragas_embeddings(judge)
    for m in (faithfulness, context_precision, context_recall):
        m.llm = llm
    answer_relevancy.llm = llm
    answer_relevancy.embeddings = embeddings

    async def score_all() -> dict:
        out = {}
        for name, metric in (
            ("faithfulness", faithfulness),
            ("context_precision", context_precision),
            ("context_recall", context_recall),
            ("answer_relevancy", answer_relevancy),
        ):
            try:
                out[name] = await asyncio.wait_for(
                    metric.single_turn_ascore(sample), timeout=_JUDGE_TIMEOUT_SECONDS
                )
            except Exception as exc:  # noqa: BLE001 -- one bad metric must not sink the row
                print(
                    f"  judge metric {name!r} failed on {sample.user_input!r}: "
                    f"{type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
                out[name] = math.nan
        return out

    return asyncio.run(score_all())


def run(rows: list[dict], judge: JudgeConfig | None = None) -> list[dict]:
    if not rows:
        return []

    judge = judge or judge_from_settings()
    return [_score_one_sync(_to_sample(row), judge) for row in rows]
