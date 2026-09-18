"""Quantify the offset between two Ragas judges on identical answers.

Swapping the eval judge to a local model is the last migration step, and it
breaks comparability with every score recorded before it. This re-scores one
existing eval run under both judges — same questions, same answers, same
contexts — so the difference measured is purely the instrument.

Read the output as two separate things:

  delta       how far the local judge sits from the reference, per metric.
              A stable offset can be subtracted from historical numbers.
  correlation whether the two judges rank questions the same way. This is the
              one that decides whether local judging is usable at all: a high
              correlation with a large offset still preserves the deltas
              between ablation profiles, which is what the study measures.

    uv run python scripts/calibrate_judge.py                    # newest result
    uv run python scripts/calibrate_judge.py --results eval/results/....json
"""

import argparse
import datetime
import json
import math
import sys
from pathlib import Path

from app.config import settings
from eval.ragas_adapter import JudgeConfig, judge_from_settings
from eval.ragas_adapter import run as run_ragas
from eval.reporting import METRIC_KEYS

RESULTS_DIR = Path("eval/results")


def _latest_result() -> Path | None:
    if not RESULTS_DIR.exists():
        return None
    runs = sorted(RESULTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)
    return runs[-1] if runs else None


def _finite(value) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    num = sum(a * b for a, b in zip(dx, dy, strict=True))
    den = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
    return num / den if den else None


def _score(rows: list[dict], judge: JudgeConfig) -> list[dict]:
    print(f"Scoring {len(rows)} rows with {judge.name} ...")
    return run_ragas(rows, judge=judge)


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare two Ragas judges on one eval run")
    ap.add_argument("--results", default=None, help="Eval result JSON (default: newest)")
    ap.add_argument("--reference-model", default="gpt-4o-mini", help="Reference judge LLM")
    ap.add_argument(
        "--reference-embedding-model", default="text-embedding-3-small",
        help="Reference judge embeddings",
    )
    ap.add_argument("--output", default=None, help="Where to write the calibration JSON")
    args = ap.parse_args()

    path = Path(args.results) if args.results else _latest_result()
    if path is None or not path.exists():
        print("FAIL  no eval result found. Run `make eval-baseline` first.")
        return 1

    payload = json.loads(path.read_text())
    rows = [r for r in payload.get("rows", []) if r.get("answer")]
    if not rows:
        print(f"FAIL  {path} contains no scored rows.")
        return 1

    candidate = judge_from_settings()
    reference = JudgeConfig(
        model=args.reference_model,
        embedding_model=args.reference_embedding_model,
        api_key=settings.openai_api_key,
        label="reference (OpenAI)",
    )

    if not settings.openai_api_key:
        print("FAIL  OPENAI_API_KEY is required to score the reference side.")
        print("      Calibration is a one-time cost; after it the key can go.")
        return 1

    if (candidate.model, candidate.base_url) == (reference.model, reference.base_url):
        print("FAIL  the configured judge and the reference judge are identical.")
        print("      Point EVAL_JUDGE_BASE_URL/EVAL_JUDGE_MODEL at the local judge first.")
        return 1

    print(f"Run:       {path}")
    print(f"Profile:   {payload.get('profile', '?')}")
    print(f"Reference: {reference.name}")
    print(f"Candidate: {candidate.name}\n")

    ref_metrics = _score(rows, reference)
    cand_metrics = _score(rows, candidate)

    print(f"\n{'metric':<20} {'reference':>10} {'candidate':>10} {'delta':>8} {'corr':>7}")
    print("-" * 60)

    summary: dict[str, dict] = {}
    for key in METRIC_KEYS:
        pairs = [
            (a, b)
            for a, b in (
                (_finite(r.get(key)), _finite(c.get(key)))
                for r, c in zip(ref_metrics, cand_metrics, strict=False)
            )
            if a is not None and b is not None
        ]
        if not pairs:
            print(f"{key:<20} {'—':>10} {'—':>10} {'—':>8} {'—':>7}")
            summary[key] = {"n": 0}
            continue

        xs = [a for a, _ in pairs]
        ys = [b for _, b in pairs]
        ref_mean = sum(xs) / len(xs)
        cand_mean = sum(ys) / len(ys)
        delta = cand_mean - ref_mean
        corr = _pearson(xs, ys)
        mad = sum(abs(a - b) for a, b in pairs) / len(pairs)

        corr_str = f"{corr:+.2f}" if corr is not None else "—"
        print(f"{key:<20} {ref_mean:>10.3f} {cand_mean:>10.3f} {delta:>+8.3f} {corr_str:>7}")

        summary[key] = {
            "n": len(pairs),
            "reference_mean": round(ref_mean, 4),
            "candidate_mean": round(cand_mean, 4),
            "delta": round(delta, 4),
            "mean_abs_diff": round(mad, 4),
            "correlation": round(corr, 4) if corr is not None else None,
        }

    print()
    weak = [
        k for k, v in summary.items()
        if v.get("n") and (v.get("correlation") is None or v["correlation"] < 0.7)
    ]
    if weak:
        print("Low agreement on: " + ", ".join(weak))
        print("The candidate judge does not rank questions like the reference on those")
        print("metrics, so its per-profile deltas are not trustworthy. Try a larger")
        print("local judge (qwen2.5:14b or 32b) before accepting these numbers.")
    else:
        print("The candidate judge tracks the reference closely on every metric.")
        print("Subtract the deltas above to compare against pre-migration scores.")

    timestamp = datetime.datetime.now(datetime.UTC)
    out = Path(args.output) if args.output else RESULTS_DIR / f"{timestamp:%Y%m%dT%H%M%SZ}_calibration.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "timestamp_utc": timestamp.isoformat().replace("+00:00", "Z"),
        "source_run": str(path),
        "profile": payload.get("profile"),
        "rows_scored": len(rows),
        "reference": {"model": reference.model, "embedding_model": reference.embedding_model,
                      "base_url": reference.base_url or "openai"},
        "candidate": {"model": candidate.model, "embedding_model": candidate.embedding_model,
                      "base_url": candidate.base_url or "openai"},
        "metrics": summary,
    }, indent=2))
    print(f"\nWrote: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
