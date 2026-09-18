"""Per-request latency and model-usage tracing for the ablation harness.

Every helper here is a no-op unless a trace is active, so the API path pays
nothing for it. The eval harness opens one trace per question and gets back
where the wall-clock time went (by pipeline stage), how many model calls each
stage made, and how many tokens they consumed -- the cost side of the
quality-versus-cost comparison.

Stage time is exclusive: opening a stage inside another pauses the outer
one, so stage times add up to at most the total without double counting. An
LLM call is attributed to the innermost stage open when it is made.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class Trace:
    stage_seconds: Counter = field(default_factory=Counter)
    stage_calls: Counter = field(default_factory=Counter)
    llm_calls: list[dict] = field(default_factory=list)
    embedding_calls: list[dict] = field(default_factory=list)
    counters: Counter = field(default_factory=Counter)
    notes: dict = field(default_factory=dict)
    total_seconds: float = 0.0
    # [stage name, time it last started or resumed], innermost last.
    _open: list[list] = field(default_factory=list)

    def summary(self) -> dict:
        llm_seconds = sum(c["seconds"] for c in self.llm_calls)
        by_stage: dict[str, dict] = {}
        for c in self.llm_calls:
            s = by_stage.setdefault(
                c["stage"],
                {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
            )
            s["calls"] += 1
            s["prompt_tokens"] += c["prompt_tokens"]
            s["completion_tokens"] += c["completion_tokens"]
        staged = sum(self.stage_seconds.values())
        return {
            "total_seconds": round(self.total_seconds, 4),
            "stage_seconds": {k: round(v, 4) for k, v in self.stage_seconds.items()},
            "stage_calls": dict(self.stage_calls),
            "other_seconds": round(max(self.total_seconds - staged, 0.0), 4),
            "llm_calls": len(self.llm_calls),
            "llm_seconds": round(llm_seconds, 4),
            "prompt_tokens": sum(c["prompt_tokens"] for c in self.llm_calls),
            "completion_tokens": sum(c["completion_tokens"] for c in self.llm_calls),
            "llm_by_stage": by_stage,
            "embedding_calls": len(self.embedding_calls),
            "embedding_texts": sum(c["texts"] for c in self.embedding_calls),
            "embedding_tokens": sum(c["tokens"] for c in self.embedding_calls),
            "counters": dict(self.counters),
            "notes": dict(self.notes),
        }


_current_trace: ContextVar[Trace | None] = ContextVar("_current_trace", default=None)
_current_stage: ContextVar[str] = ContextVar("_current_stage", default="unattributed")


@contextmanager
def trace() -> Iterator[Trace]:
    """Collect telemetry for everything run inside the block."""
    t = Trace()
    token = _current_trace.set(t)
    start = time.perf_counter()
    try:
        yield t
    finally:
        t.total_seconds = time.perf_counter() - start
        _current_trace.reset(token)


@contextmanager
def stage(name: str) -> Iterator[None]:
    t = _current_trace.get()
    if t is None:
        yield
        return
    now = time.perf_counter()
    if t._open:
        outer = t._open[-1]
        t.stage_seconds[outer[0]] += now - outer[1]
    t._open.append([name, now])
    token = _current_stage.set(name)
    try:
        yield
    finally:
        end = time.perf_counter()
        _, started = t._open.pop()
        t.stage_seconds[name] += end - started
        t.stage_calls[name] += 1
        if t._open:
            t._open[-1][1] = end
        _current_stage.reset(token)


def record_llm(model: str, usage: dict, seconds: float) -> None:
    t = _current_trace.get()
    if t is None:
        return
    t.llm_calls.append(
        {
            "stage": _current_stage.get(),
            "model": model,
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "seconds": round(seconds, 4),
        }
    )


def record_embedding(texts: int, tokens: int, seconds: float, cache_hits: int) -> None:
    t = _current_trace.get()
    if t is None:
        return
    t.embedding_calls.append(
        {
            "stage": _current_stage.get(),
            "texts": texts,
            "tokens": tokens,
            "seconds": round(seconds, 4),
            "cache_hits": cache_hits,
        }
    )


def incr(name: str, n: int = 1) -> None:
    t = _current_trace.get()
    if t is None:
        return
    t.counters[name] += n


def annotate(key: str, value: object) -> None:
    """Attach a per-request decision (e.g. CRAG's grade) to the trace."""
    t = _current_trace.get()
    if t is None:
        return
    t.notes[key] = value
