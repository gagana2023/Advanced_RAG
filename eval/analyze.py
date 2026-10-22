"""Compare every profile of one eval campaign: quality, latency and cost.

    uv run python -m eval.analyze --tag 20261022-protocol

Reads eval/results/<tag>_<profile>.json for each profile present and writes a
Markdown report plus a JSON copy to eval/results/analysis/. It refuses to
compare runs measured against different corpora, models, goldens or judges.

Every comparison is paired by question: a delta is the mean of per-question
differences over the questions scored in both runs, and its 95% interval is a
percentile bootstrap over those questions (10,000 resamples). Intervals are
not adjusted for the number of comparisons made.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

import numpy as np

from eval.profiles import PROFILES

QUALITY = ["faithfulness", "context_precision", "context_recall", "answer_relevancy"]
SHORT = {
    "faithfulness": "Faithfulness",
    "context_precision": "Context precision",
    "context_recall": "Context recall",
    "answer_relevancy": "Answer relevancy",
    "source_overlap": "Expected-source overlap",
    "latency": "Latency (s)",
    "llm_calls": "LLM calls",
    "tokens": "LLM tokens (in+out)",
}

# Notional hosted price for the answer/grader model, used only to put the
# measured token counts on a dollar scale. Everything in this study runs
# locally, so the real marginal cost is GPU time, reported separately.
# OpenRouter listing for qwen/qwen-2.5-7b-instruct, retrieved 2026-10-22.
DEFAULT_PRICE_IN = 0.10
DEFAULT_PRICE_OUT = 0.20
PRICE_SOURCE = "OpenRouter, qwen/qwen-2.5-7b-instruct, retrieved 22 Oct 2026"

FACTORIAL = ("naive", "hybrid", "dense+rerank", "hybrid+rerank")
ADDITIONS = [
    ("hybrid+rerank+hyde", "hybrid+rerank", "+ HyDE"),
    ("hybrid+rerank+crag", "hybrid+rerank", "+ CRAG"),
    ("hybrid+rerank+self_rag", "hybrid+rerank", "+ Self-RAG"),
    ("all", "hybrid+rerank", "+ HyDE + CRAG + Self-RAG (all)"),
    ("all", "naive", "all vs naive"),
]


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v))


def per_question(run: dict, measure: str) -> dict[str, float]:
    out = {}
    for r in run["rows"]:
        if measure in QUALITY:
            v = (r.get("ragas_metrics") or {}).get(measure)
        elif measure == "source_overlap":
            v = (r.get("source_overlap") or {}).get("overlap_pct")
        elif not r.get("telemetry") or r.get("suspended_seconds") or r.get("battery_seconds"):
            v = None
        elif measure == "latency":
            v = r["telemetry"]["total_seconds"]
        elif measure == "llm_calls":
            v = r["telemetry"]["llm_calls"]
        elif measure == "tokens":
            v = r["telemetry"]["prompt_tokens"] + r["telemetry"]["completion_tokens"]
        else:
            raise ValueError(measure)
        if _finite(v):
            out[r["id"]] = float(v)
    return out


def bootstrap_mean_ci(values: np.ndarray, seed: int = 0, n: int = 10_000) -> tuple[float, float]:
    if len(values) < 2:
        return (math.nan, math.nan)
    rng = np.random.default_rng(seed)
    means = values[rng.integers(0, len(values), (n, len(values)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def contrast(per_q: list[dict[str, float]], weights: list[float]) -> dict | None:
    """Mean and bootstrap CI of sum(w_i * x_i) per question, over shared questions."""
    ids = sorted(set.intersection(*(set(p) for p in per_q)))
    if len(ids) < 2:
        return None
    d = np.array([sum(w * p[i] for w, p in zip(weights, per_q, strict=True)) for i in ids])
    lo, hi = bootstrap_mean_ci(d)
    return {
        "n": len(ids),
        "mean": float(d.mean()),
        "ci": [lo, hi],
        "wins": int((d > 1e-9).sum()),
        "ties": int((abs(d) <= 1e-9).sum()),
        "losses": int((d < -1e-9).sum()),
    }


def check_comparable(runs: dict[str, dict]) -> list[str]:
    problems = []

    def field(run: dict, *path):
        cur = run
        for p in path:
            cur = (cur or {}).get(p)
        return cur

    for label, path in (
        ("corpus", ("run", "corpus", "sha256")),
        ("golden set", ("run", "goldens_sha256")),
        ("model digests", ("run", "model_digests")),
        ("judge", ("judge",)),
        ("routing", ("routing",)),
    ):
        values = {name: json.dumps(field(r, *path), sort_keys=True) for name, r in runs.items()}
        if len(set(values.values())) > 1:
            problems.append(f"{label} differs across runs: {values}")
    for name, r in runs.items():
        if r["flags"] != PROFILES[name]:
            problems.append(f"{name}: flags {r['flags']} differ from eval/profiles.py")
    ids = {name: {row["id"] for row in r["rows"]} for name, r in runs.items()}
    if len({frozenset(v) for v in ids.values()}) > 1:
        problems.append(
            "question sets differ: " + ", ".join(f"{k}={len(v)}" for k, v in ids.items())
        )
    return problems


def _fmt(x: float, digits: int = 3, signed: bool = False) -> str:
    if x is None or not _finite(x):
        return "n/a"
    return f"{x:+.{digits}f}" if signed else f"{x:.{digits}f}"


def _fmt_contrast(c: dict | None, digits: int = 3) -> str:
    if c is None:
        return "n/a"
    star = "" if c["ci"][0] <= 0 <= c["ci"][1] else " *"
    return (
        f"{_fmt(c['mean'], digits, True)} "
        f"[{_fmt(c['ci'][0], digits, True)}, {_fmt(c['ci'][1], digits, True)}]{star}"
    )


def _probe_tps(probe: dict | None) -> float | None:
    if not probe:
        return None
    return median(s["tokens_per_second"] for s in probe["samples"] if s["tokens_per_second"])


def analyze(runs: dict[str, dict], price_in: float, price_out: float,
            replicates: dict[str, dict]) -> tuple[str, dict]:
    names = list(runs)
    md: list[str] = []
    out: dict = {"profiles": names, "price": {"in": price_in, "out": price_out, "source": PRICE_SOURCE}}

    first = runs[names[0]]
    corpus = first.get("run", {}).get("corpus", {})
    md += [
        f"# Ablation results: `{first.get('tag')}`",
        "",
        "## Run integrity",
        "",
        f"- Profiles: {', '.join(f'`{n}`' for n in names)}",
        f"- Questions per profile: {', '.join(str(len(runs[n]['rows'])) for n in names)} "
        f"(skipped: {', '.join(str(len(runs[n]['skipped'])) for n in names)})",
        f"- Corpus: {corpus.get('points')} chunks from {corpus.get('sources')} files; "
        f"{corpus.get('signal_points')} signal chunks from {corpus.get('signal_sources')} files "
        f"({_fmt(100 * corpus.get('noise_points', 0) / max(corpus.get('points', 1), 1), 1)}% noise by chunk); "
        f"sha256 `{str(corpus.get('sha256'))[:16]}…`",
        f"- Answer and grader model: `{first['system_under_test']['llm_model_answer']}`; "
        f"judge: `{first['judge']['model']}` with `{first['judge']['embedding_model']}` embeddings",
        f"- Routing: `{first.get('routing')}`; code: `{first.get('run', {}).get('git', {}).get('commit', '')[:10]}`",
    ]
    problems = check_comparable(runs)
    out["integrity_problems"] = problems
    md += [f"- **Not comparable:** {p}" for p in problems] or ["- All runs share the same corpus hash, golden set, model digests, judge and routing."]

    # ---- Quality by profile -------------------------------------------------
    md += ["", "## Quality by profile", "",
           "Mean with 95% bootstrap interval; the count of valid judge scores is in parentheses.", ""]
    header = "| Profile | " + " | ".join(SHORT[m] for m in QUALITY + ["source_overlap"]) + " |"
    md += [header, "|" + "---|" * (len(QUALITY) + 2)]
    out["quality"] = {}
    for n in names:
        cells = []
        out["quality"][n] = {}
        for m in QUALITY + ["source_overlap"]:
            vals = np.array(list(per_question(runs[n], m).values()))
            lo, hi = bootstrap_mean_ci(vals)
            mean = float(vals.mean()) if len(vals) else math.nan
            out["quality"][n][m] = {"mean": mean, "ci": [lo, hi], "n": len(vals)}
            cells.append(f"{_fmt(mean)} [{_fmt(lo)}, {_fmt(hi)}] ({len(vals)})")
        md.append(f"| `{n}` | " + " | ".join(cells) + " |")

    # ---- 2x2 factorial ------------------------------------------------------
    measures = QUALITY + ["source_overlap", "latency", "tokens"]
    if all(p in runs for p in FACTORIAL):
        D, H, R, HR = (runs[p] for p in FACTORIAL)
        md += ["", "## Separating hybrid search from reranking (2×2)", "",
               "`naive` (dense), `hybrid`, `dense+rerank` and `hybrid+rerank` cross the two factors. "
               "A main effect is the change from switching that factor on, averaged over the other "
               "factor's two levels; the interaction is how much more (or less) reranking adds on top "
               "of hybrid retrieval than on top of dense retrieval. `*` marks an interval that excludes zero.", "",
               "| Measure | Hybrid main effect | Rerank main effect | Interaction | hybrid − naive | dense+rerank − naive | hybrid+rerank − naive |",
               "|---|---|---|---|---|---|---|"]
        out["factorial"] = {}
        for m in measures:
            d, h, r, hr = (per_question(x, m) for x in (D, H, R, HR))
            digits = 2 if m == "latency" else (0 if m == "tokens" else 3)
            res = {
                "hybrid_main": contrast([d, h, r, hr], [-0.5, 0.5, -0.5, 0.5]),
                "rerank_main": contrast([d, h, r, hr], [-0.5, -0.5, 0.5, 0.5]),
                "interaction": contrast([d, h, r, hr], [1, -1, -1, 1]),
                "hybrid_vs_naive": contrast([d, h], [-1, 1]),
                "rerank_vs_naive": contrast([d, r], [-1, 1]),
                "both_vs_naive": contrast([d, hr], [-1, 1]),
            }
            out["factorial"][m] = res
            md.append(f"| {SHORT[m]} | " + " | ".join(_fmt_contrast(c, digits) for c in res.values()) + " |")

    # ---- Single-factor additions -------------------------------------------
    present = [(a, b, label) for a, b, label in ADDITIONS if a in runs and b in runs]
    if present:
        md += ["", "## Adding HyDE, CRAG and Self-RAG", "",
               "Each row is paired against the profile it extends. Wins/ties/losses count questions "
               "whose score went up, stayed the same or went down.", "",
               "| Change | " + " | ".join(SHORT[m] for m in measures) + " |",
               "|" + "---|" * (len(measures) + 1)]
        out["additions"] = {}
        for a, b, label in present:
            row, res = [], {}
            for m in measures:
                digits = 2 if m == "latency" else (0 if m == "tokens" else 3)
                c = contrast([per_question(runs[b], m), per_question(runs[a], m)], [-1, 1])
                res[m] = c
                row.append(_fmt_contrast(c, digits))
            out["additions"][f"{a} vs {b}"] = res
            md.append(f"| {label} (`{a}` − `{b}`) | " + " | ".join(row) + " |")
        md += ["", "Wins / ties / losses on context precision:", ""]
        for a, b, label in present:
            c = out["additions"][f"{a} vs {b}"]["context_precision"]
            if c:
                md.append(f"- {label}: {c['wins']} / {c['ties']} / {c['losses']} (n={c['n']})")

    # ---- Latency and cost ---------------------------------------------------
    md += ["", "## Latency and cost per question", "",
           "Generation only (retrieval, reranking, web search and every model call the profile makes), "
           "measured on a cold path: query cache off, models and indexes loaded before the first question. "
           "Scoring by the judge is excluded. LLM seconds are time spent waiting on the local model, a proxy "
           "for GPU time. The notional cost prices the measured tokens at "
           f"${price_in:.2f} / ${price_out:.2f} per million input / output tokens ({PRICE_SOURCE}); "
           "the real marginal cost of this local setup is the GPU time.", "",
           "| Profile | Mean s | p50 s | p95 s | × naive | LLM calls | Tokens in | Tokens out | LLM s | Notional $ / 1k q | Web searches | Other |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    out["latency_cost"] = {}
    base_lat = (runs.get("naive", {}).get("latency_cost") or {}).get("latency_seconds", {}).get("mean")
    for n in names:
        lc = runs[n].get("latency_cost") or {}
        if not lc:
            md.append(f"| `{n}` | no telemetry | | | | | | | | | | |")
            continue
        lat, pq = lc["latency_seconds"], lc["per_question"]
        dollars = 1000 * (pq["prompt_tokens"] * price_in + pq["completion_tokens"] * price_out) / 1e6
        extras = []
        if "crag_web_fallback_rate" in lc:
            extras.append(f"web fallback {100 * lc['crag_web_fallback_rate']:.0f}%")
        if "reflection_regenerated_rate" in lc:
            extras.append(f"regenerated {100 * lc['reflection_regenerated_rate']:.0f}%")
        if lc.get("empty_context_rows"):
            extras.append(f"{lc['empty_context_rows']} rows with no context")
        out["latency_cost"][n] = {**lc, "notional_usd_per_1k": dollars}
        md.append(
            f"| `{n}` | {lat['mean']:.1f} | {lat['p50']:.1f} | {lat['p95']:.1f} | "
            f"{(lat['mean'] / base_lat) if base_lat else math.nan:.2f} | {pq['llm_calls']:.2f} | "
            f"{pq['prompt_tokens']:.0f} | {pq['completion_tokens']:.0f} | {pq['llm_seconds']:.1f} | "
            f"{dollars:.3f} | {pq.get('web_searches', 0):.2f} | {'; '.join(extras)} |"
        )

    stages = sorted({s for n in names for s in (runs[n].get("latency_cost") or {}).get("stage_seconds_mean", {})})
    if stages:
        md += ["", "Where the time goes (mean seconds per question, by pipeline stage):", "",
               "| Profile | " + " | ".join(stages) + " |", "|" + "---|" * (len(stages) + 1)]
        for n in names:
            sm = (runs[n].get("latency_cost") or {}).get("stage_seconds_mean", {})
            md.append(f"| `{n}` | " + " | ".join(f"{sm.get(s, 0):.2f}" for s in stages) + " |")

    md += ["", "GPU throughput on a fixed prompt (median tokens/s), probed before, every 50 questions "
           "during and after each profile's generation. A profile whose probes stray more than 10% "
           "from the campaign median ran on a faster or slower GPU, and its latency is not comparable.", "",
           "| Profile | Before | Min during | Max during | After | Sleeps detected | Battery pauses / re-runs |",
           "|---|---|---|---|---|---|---|"]
    probe_medians = {}
    for n in names:
        g = runs[n].get("generation") or {}
        during = [_probe_tps(p["probe"]) for p in g.get("probes", [])]
        all_tps = [x for x in [_probe_tps(g.get("probe_before")), *during, _probe_tps(g.get("probe_after"))] if x]
        probe_medians[n] = all_tps
        suspends = g.get("suspends", [])
        battery = g.get("battery", [])
        pauses = sum(1 for b in battery if b["type"] == "power" and b["state"] == "battery")
        reruns = [b["id"] for b in battery if b["type"] == "battery"]
        md.append(
            f"| `{n}` | {_fmt(_probe_tps(g.get('probe_before')), 1)} | "
            f"{_fmt(min(during), 1) if during else 'n/a'} | {_fmt(max(during), 1) if during else 'n/a'} | "
            f"{_fmt(_probe_tps(g.get('probe_after')), 1)} | "
            f"{len(suspends)}{' (' + ', '.join(s['id'] for s in suspends) + ' re-run)' if suspends else ''} | "
            f"{pauses} / {len(reruns)}{' (' + ', '.join(reruns) + ')' if reruns else ''} |"
        )
    pooled = [x for v in probe_medians.values() for x in v]
    if pooled:
        centre = median(pooled)
        drifted = [n for n, v in probe_medians.items() if any(abs(x - centre) / centre > 0.10 for x in v)]
        out["gpu_drift_profiles"] = drifted
        if drifted:
            problems.append(f"GPU throughput strayed >10% from {centre:.1f} tok/s during: {', '.join(drifted)}")
            md.append(f"\n**GPU drift:** {', '.join(f'`{n}`' for n in drifted)} had a probe more than 10% from {centre:.1f} tok/s.")

    # ---- Replicates of earlier runs ----------------------------------------
    if replicates:
        md += ["", "## Agreement with the September runs", "",
               "The same profile run twice. Rows the September router sent to the SQL or combined "
               "path are excluded, since this campaign always takes the RAG path. If the index is "
               "unchanged, retrieval for these profiles is deterministic, so identical contexts "
               "are evidence that both runs searched the same corpus; the remaining score "
               "differences then come from the answer model and the judge.", ""]
        out["replicates"] = {}
        rep_rows = []
        for n, old in replicates.items():
            if n not in runs:
                continue
            rag_ids = {
                r["id"] for r in old["rows"]
                if "query_results" not in r["actual_sources"] and "database query" not in r["actual_sources"]
            }
            new_rows = {r["id"]: r for r in runs[n]["rows"]}
            paired = [(r, new_rows[r["id"]]) for r in old["rows"] if r["id"] in rag_ids and r["id"] in new_rows]
            same_ctx = sum(a["contexts"] == b["contexts"] for a, b in paired)
            same_ans = sum(a["answer"] == b["answer"] for a, b in paired)
            out["replicates"][n] = {"identical_contexts": same_ctx, "identical_answers": same_ans, "n": len(paired)}
            md.append(
                f"- `{n}`: identical retrieved contexts on {same_ctx} of {len(paired)} questions; "
                f"identical answers on {same_ans}."
            )
            for m in QUALITY:
                a = {k: v for k, v in per_question(old, m).items() if k in rag_ids}
                b = per_question(runs[n], m)
                c = contrast([a, b], [-1, 1])
                ids = sorted(set(a) & set(b))
                r = float(np.corrcoef([a[i] for i in ids], [b[i] for i in ids])[0, 1]) if len(ids) > 2 else math.nan
                out["replicates"][n][m] = {"contrast": c, "r": r}
                rep_rows.append(
                    f"| `{n}` | {SHORT[m]} | {c['n'] if c else 0} | "
                    f"{_fmt(np.mean([a[i] for i in ids]) if ids else math.nan)} | "
                    f"{_fmt(np.mean([b[i] for i in ids]) if ids else math.nan)} | "
                    f"{_fmt_contrast(c)} | {_fmt(r, 2)} |"
                )
        md += ["", "| Profile | Measure | n | September | October | Difference | Per-question r |",
               "|---|---|---|---|---|---|---|", *rep_rows]
    return "\n".join(md) + "\n", out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--results-dir", default="eval/results")
    ap.add_argument("--price-in", type=float, default=DEFAULT_PRICE_IN, help="USD per 1M input tokens")
    ap.add_argument("--price-out", type=float, default=DEFAULT_PRICE_OUT, help="USD per 1M output tokens")
    ap.add_argument(
        "--replicate", action="append", default=[], metavar="PROFILE=PATH",
        help="An earlier run of the same profile to check agreement against",
    )
    args = ap.parse_args()

    results = Path(args.results_dir)
    runs = {}
    for name in PROFILES:
        path = results / f"{args.tag}_{name}.json"
        if path.exists():
            runs[name] = json.loads(path.read_text(encoding="utf-8"))
    if not runs:
        raise SystemExit(f"No results for tag {args.tag!r} in {results}")
    replicates = {}
    for spec in args.replicate:
        name, _, path = spec.partition("=")
        replicates[name] = json.loads(Path(path).read_text(encoding="utf-8"))

    md, data = analyze(runs, args.price_in, args.price_out, replicates)
    out_dir = results / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{args.tag}.md").write_text(md, encoding="utf-8")
    (out_dir / f"{args.tag}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(md)
    print(f"Wrote {out_dir / (args.tag + '.md')}")


if __name__ == "__main__":
    main()
