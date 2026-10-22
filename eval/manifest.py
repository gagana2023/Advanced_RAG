"""What a run was measured against, recorded alongside its scores.

Identical question IDs do not prove two runs saw the same index, models or
code. Each run therefore records a content hash of the Qdrant collection, the
Ollama model digests, the git revision and the golden-set hash, so the
analysis can refuse to compare runs that differ in any of them.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import platform
import subprocess
import time
from pathlib import Path

import httpx

from app.config import settings
from app.services.llm_service import generate
from app.services.vector_store import _scroll_all_points, get_client

_SIGNAL_DIR = Path("seed/docs/true_data")


def corpus_manifest() -> dict:
    """Content hash of every indexed chunk, plus its signal/noise make-up."""
    points = _scroll_all_points(get_client())
    signal_names = {p.name for p in _SIGNAL_DIR.iterdir() if p.is_file()}
    digests = []
    sources: dict[str, int] = {}
    for p in points:
        payload = p.payload or {}
        source = payload.get("source", "")
        text = payload.get("text", "")
        digests.append(hashlib.sha256(f"{source}\0{text}".encode()).hexdigest())
        sources[source] = sources.get(source, 0) + 1
    digests.sort()
    signal_points = sum(n for s, n in sources.items() if Path(s).name in signal_names)
    return {
        "collection": settings.qdrant_collection,
        "points": len(points),
        "sources": len(sources),
        "signal_sources": sum(1 for s in sources if Path(s).name in signal_names),
        "signal_points": signal_points,
        "noise_points": len(points) - signal_points,
        "sha256": hashlib.sha256("\n".join(digests).encode()).hexdigest(),
    }


def _git() -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], capture_output=True, text=True, check=True
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    return {
        "commit": run("rev-parse", "HEAD"),
        "dirty": [line[3:] for line in run("status", "--porcelain").splitlines()],
    }


def _ollama_digests(models: set[str]) -> dict:
    """Model digests from Ollama, so a re-pulled tag can't pass as unchanged."""
    base = settings.llm_base_url.strip().rstrip("/")
    if not base:
        return {}
    base = base.removesuffix("/v1")
    try:
        tags = httpx.get(f"{base}/api/tags", timeout=10).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return {}
    by_name = {}
    for m in tags:
        by_name[m["name"]] = m.get("digest", "")
        by_name.setdefault(m["name"].removesuffix(":latest"), m.get("digest", ""))
    return {m: by_name.get(m, "") for m in sorted(models)}


def _gpu() -> str:
    try:
        return subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _version(pkg: str) -> str:
    try:
        return importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        return ""


def run_manifest(goldens_path: str | Path) -> dict:
    return {
        "git": _git(),
        "goldens_sha256": hashlib.sha256(Path(goldens_path).read_bytes()).hexdigest(),
        "corpus": corpus_manifest(),
        "model_digests": _ollama_digests(
            {
                settings.llm_model_answer,
                settings.llm_model_grader,
                settings.embedding_model,
                settings.eval_judge_model,
                settings.eval_judge_embedding_model,
            }
        ),
        "reranker": {"backend": settings.reranker_backend, "model": settings.reranker_model},
        "settings": {
            "reranker_initial_top_k": settings.reranker_initial_top_k,
            "hyde_num_hypotheses": settings.hyde_num_hypotheses,
            "crag_relevance_threshold": settings.crag_relevance_threshold,
            "web_search_backend": settings.web_search_backend,
            "reflection_min_score": settings.reflection_min_score,
            "max_reflection_retries": settings.max_reflection_retries,
        },
        "host": {"platform": platform.platform(), "gpu": _gpu()},
        "packages": {p: _version(p) for p in ("ragas", "sentence-transformers", "torch", "openai")},
    }


_PROBE_PROMPT = "Count from 1 to 60, separated by single spaces. Output only the numbers."


def throughput_probe(repeats: int = 3) -> dict:
    """Time a fixed generation, to detect GPU drift (thermals, background load).

    Profiles are generated one after another over several hours, so a slower
    GPU late in the run would otherwise be billed to whichever profile ran then.
    """
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        out = generate("You are a precise assistant.", _PROBE_PROMPT)
        seconds = time.perf_counter() - start
        tokens = out["usage"]["completion_tokens"]
        samples.append(
            {"seconds": round(seconds, 3), "completion_tokens": tokens,
             "tokens_per_second": round(tokens / seconds, 2) if seconds else None}
        )
    return {"samples": samples}
