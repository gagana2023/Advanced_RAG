from __future__ import annotations

import math
from statistics import mean

METRIC_KEYS = [
    "faithfulness",
    "context_precision",
    "context_recall",
    "answer_relevancy",
]

def aggregate(rows: list[dict]) -> dict:
    out: dict = {}
    for k in METRIC_KEYS:
        # Ragas marks a failed judge call (timeout, unparseable output) as
        # float('nan'), not None. `nan is not None` is True, so this filter
        # previously let NaN through; any arithmetic involving NaN produces
        # NaN, so ONE failed question silently zeroed every aggregate score
        # for the whole run -- with no error, just a table of "nan".
        vals = [
            v
            for r in rows
            if r.get("ragas_metrics")
            for v in [r["ragas_metrics"].get(k)]
            if v is not None and not (isinstance(v, float) and math.isnan(v))
        ]
        out[k] = round(mean(vals), 3) if vals else None
        out[f"{k}_n"] = len(vals)
    out["forbidden_violations"] = sum(
        1 for r in rows if not r.get("forbidden_check", {}).get("passed", True)
    )
    return out


def _quantile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolated quantile of an already-sorted list."""
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def latency_cost(rows: list[dict]) -> dict:
    """Per-question latency and model usage, from each row's telemetry trace.

    Every row is generated on a cold path (query cache off, models and indexes
    warmed up first), so these are comparable across profiles of one campaign.
    Counters a profile never touches (web searches without CRAG, say) count as
    zero rather than being left out, so means are over the same questions.
    """
    timed = [
        r for r in rows
        if r.get("telemetry") and not r.get("suspended_seconds") and not r.get("battery_seconds")
    ]
    tel = [r["telemetry"] for r in timed]
    if not tel:
        return {}
    n = len(tel)
    lat = sorted(t["total_seconds"] for t in tel)
    stages = sorted({k for t in tel for k in t["stage_seconds"]})
    counters = sorted({k for t in tel for k in t["counters"]})

    def per_q(key: str) -> float:
        return round(sum(t[key] for t in tel) / n, 3)

    out: dict = {
        "n": n,
        "latency_seconds": {
            "mean": round(mean(lat), 3),
            "p50": round(_quantile(lat, 0.50), 3),
            "p90": round(_quantile(lat, 0.90), 3),
            "p95": round(_quantile(lat, 0.95), 3),
            "max": round(lat[-1], 3),
        },
        "per_question": {
            **{
                k: per_q(k)
                for k in (
                    "llm_calls",
                    "prompt_tokens",
                    "completion_tokens",
                    "llm_seconds",
                    "embedding_texts",
                    "embedding_tokens",
                )
            },
            **{c: round(sum(t["counters"].get(c, 0) for t in tel) / n, 3) for c in counters},
        },
        "stage_seconds_mean": {
            s: round(sum(t["stage_seconds"].get(s, 0.0) for t in tel) / n, 3) for s in stages
        },
        "totals": {
            "wall_seconds": round(sum(lat), 1),
            "llm_calls": sum(t["llm_calls"] for t in tel),
            "prompt_tokens": sum(t["prompt_tokens"] for t in tel),
            "completion_tokens": sum(t["completion_tokens"] for t in tel),
        },
        "empty_context_rows": sum(1 for r in rows if r.get("telemetry") and not r["contexts"]),
        "suspended_rows_excluded": sum(1 for r in rows if r.get("suspended_seconds")),
        "battery_rows_excluded": sum(1 for r in rows if r.get("battery_seconds")),
    }
    crag = [t["notes"] for t in tel if "crag_used_web" in t.get("notes", {})]
    if crag:
        out["crag_web_fallback_rate"] = round(sum(1 for c in crag if c["crag_used_web"]) / len(crag), 3)
    reflected = [r for r in timed if "reflect" in r["telemetry"]["stage_calls"]]
    if reflected:
        out["reflection_regenerated_rate"] = round(
            sum(1 for r in reflected if r.get("reflection_iterations", 0) > 0) / len(reflected), 3
        )
        out["reflection_iterations_mean"] = round(
            sum(r.get("reflection_iterations", 0) for r in reflected) / len(reflected), 3
        )
    return out


def print_table(payload: dict) -> None:
    """Print a markdown table of per-question results + aggregate row.

    Args:
        payload: The full result payload dict (profile, mode, rows, aggregate).
    """
    print(f"\n## Eval — profile={payload['profile']} mode={payload['mode']}")
    print(f"Skipped: {len(payload['skipped'])}")
    print()
    print(
        "| id | feature | faith | ctx_prec | ctx_recall | ans_rel | forbidden |"
    )
    print(
        "|----|---------|-------|----------|------------|---------|-----------|"
    )

    for r in payload["rows"]:
        m = r.get("ragas_metrics") or {}
        fb = (
            "OK"
            if r["forbidden_check"]["passed"]
            else f"FAIL: {r['forbidden_check']['hits']}"
        )
        print(
            f"| {r['id']} | {r['demonstrates_feature']} | "
            f"{m.get('faithfulness', 0):.2f} | "
            f"{m.get('context_precision', 0):.2f} | "
            f"{m.get('context_recall', 0):.2f} | "
            f"{m.get('answer_relevancy', 0):.2f} | {fb} |"
        )

    if not payload["rows"]:
        print("(no rows evaluated — all goldens skipped)")
        return

    a = payload["aggregate"]
    n = len(payload["rows"])

    print(
        f"| **AGG** | — | **{a['faithfulness']}** | "
        f"**{a['context_precision']}** | **{a['context_recall']}** | "
        f"**{a['answer_relevancy']}** | "
        f"violations={a['forbidden_violations']} |"
    )
    # How many of the n scored rows actually contributed to each mean, so a
    # partial-failure run is visible in the table rather than looking identical
    # to a clean one.
    print(
        f"| scored | — | {a['faithfulness_n']}/{n} | "
        f"{a['context_precision_n']}/{n} | {a['context_recall_n']}/{n} | "
        f"{a['answer_relevancy_n']}/{n} | |"
    )

    lc = payload.get("latency_cost") or {}
    if lc:
        lat, pq = lc["latency_seconds"], lc["per_question"]
        print(
            f"\nLatency per question: mean {lat['mean']}s, p50 {lat['p50']}s, "
            f"p95 {lat['p95']}s | LLM calls {pq['llm_calls']}, "
            f"tokens in/out {pq['prompt_tokens']:.0f}/{pq['completion_tokens']:.0f}"
        )
