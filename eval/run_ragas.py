from __future__ import annotations

import argparse
import datetime
import json
import sys
import threading
import time
from pathlib import Path

from app.config import settings
from app.services import telemetry
from app.services.query_cache_service import query_cache
from eval.invokers import ServiceInvoker, SkippedIntent
from eval.manifest import run_manifest, throughput_probe
from eval.post_checks import forbidden_keywords_check, source_overlap
from eval.profiles import PROFILES
from eval.ragas_adapter import judge_from_settings
from eval.ragas_adapter import run as run_ragas
from eval.reporting import aggregate, latency_cost, print_table
from eval.schema import load_goldens

GEN_DIR = Path("eval/results/gen")
_PROBE_EVERY = 50


def _utc_now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z")


def _load_records(path: Path) -> list[dict]:
    """Read a generation JSONL, dropping a line torn by a crash mid-write.

    The file is rewritten without the torn line, so records appended on resume
    start on a fresh line instead of being glued onto the fragment.
    """
    if not path.exists():
        return []
    records, torn = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            torn = True
    if torn:
        path.write_text(
            "".join(json.dumps(r, default=str) + "\n" for r in records), encoding="utf-8"
        )
    return records


def _on_ac_power() -> bool:
    """False only when Windows reports the machine running on battery."""
    if sys.platform != "win32":
        return True
    import ctypes

    class _PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    status = _PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return True
    return status.ACLineStatus != 0  # 1 = on AC, 255 = unknown


def _overlap(spans: list[tuple[float, float]], start: float, end: float) -> float:
    return sum(min(b, end) - max(a, start) for a, b in spans if a < end and b > start)


class _PowerWatch(threading.Thread):
    """Notices the machine sleeping or on battery, so questions timed then are redone.

    Sleep: a thread that wakes every half second cannot run while the system
    is suspended, so when it resumes, the gap since its last tick is the
    sleep. The first campaign lost a night this way: one question's LLM call
    "took" 9.8 hours because the laptop was put to sleep mid-call.

    Battery: unplugged, this laptop's GPU runs about 25% slower (38 against
    51 tokens/s on the throughput probe), which silently inflated two hours
    of the second campaign's Self-RAG latencies.
    """

    def __init__(self, threshold: float = 10.0) -> None:
        super().__init__(daemon=True)
        self.threshold = threshold
        self.gaps: list[tuple[float, float]] = []
        self.battery: list[tuple[float, float]] = []
        self.battery_since: float | None = None
        self.last_tick = time.monotonic()

    def run(self) -> None:
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            if now - self.last_tick > self.threshold:
                self.gaps.append((self.last_tick, now))
            on_ac = _on_ac_power()
            if not on_ac and self.battery_since is None:
                # Unplugged at some point since the last tick; assume the start.
                self.battery_since = self.last_tick
            elif on_ac and self.battery_since is not None:
                self.battery.append((self.battery_since, now))
                self.battery_since = None
            self.last_tick = now

    def _tick_past(self, end: float) -> None:
        # Wait for a tick after `end`, so a sleep or unplug that ended just
        # before the question finished has already been recorded.
        while self.last_tick < end:
            time.sleep(0.05)

    def suspended_during(self, start: float, end: float) -> float:
        """Seconds of suspension overlapping [start, end]."""
        self._tick_past(end)
        return _overlap(self.gaps, start, end)

    def on_battery_during(self, start: float, end: float) -> float:
        """Seconds on battery overlapping [start, end]."""
        self._tick_past(end)
        since = self.battery_since
        open_span = [(since, self.last_tick)] if since is not None else []
        return _overlap(self.battery + open_span, start, end)


def _wait_for_ac(write=None, gid: str | None = None) -> None:
    """Hold the run while on battery; anything timed now would run on a slower GPU."""
    if _on_ac_power():
        return
    since = time.monotonic()
    print("  on battery: paused until AC power returns", file=sys.stderr)
    if write:
        write({"type": "power", "utc": _utc_now(), "id": gid, "state": "battery"})
    while not _on_ac_power():
        time.sleep(5)
    print(f"  AC power back after {time.monotonic() - since:.0f}s; resuming", file=sys.stderr)
    if write:
        write(
            {
                "type": "power", "utc": _utc_now(), "id": gid, "state": "ac",
                "waited_seconds": round(time.monotonic() - since, 1), "probe": throughput_probe(),
            }
        )


def _warm_up(flags: dict) -> None:
    """Load every model and index before the first timed question.

    Without this the first question of a run is billed for loading the LLM
    into GPU memory, fitting the TF-IDF index over the whole collection and
    loading the cross-encoder -- seconds of one-off cost that would land on
    whichever profile happened to run first.
    """
    from app.services.embedding_service import embed_texts
    from app.services.llm_service import generate
    from app.services.reranking import _cross_encoder
    from app.services.vector_store import _build_sparse_index, search
    from app.services.web_search import search_web, web_search_configured

    search(embed_texts(["warm-up"])[0], top_k=1)
    _build_sparse_index()
    if settings.reranker_backend == "local":
        _cross_encoder(settings.reranker_model)
    generate("You are a helpful assistant.", "Reply with OK.")
    if flags.get("enable_crag") and web_search_configured():
        search_web("kubernetes pod")


def generate_phase(args, flags: dict, goldens: list, gen_path: Path) -> None:
    records = _load_records(gen_path)
    if records and not args.resume:
        sys.exit(f"{gen_path} already exists; pass --resume to continue it.")
    if any(r["type"] == "end" for r in records):
        print(f"Generation already complete: {gen_path}", file=sys.stderr)
        return

    # Every profile pays the same cold path. Left on, the first profile would
    # warm the embedding cache and every later profile would look faster.
    query_cache.enabled = False
    _wait_for_ac()
    _warm_up(flags)
    manifest = run_manifest(args.questions)

    meta = next((r for r in records if r["type"] == "meta"), None)
    gen_path.parent.mkdir(parents=True, exist_ok=True)
    with gen_path.open("a", encoding="utf-8") as f:

        def write(record: dict) -> None:
            f.write(json.dumps(record, default=str) + "\n")
            f.flush()

        if meta is None:
            write(
                {
                    "type": "meta",
                    "profile": args.profile,
                    "flags": flags,
                    "routing": args.routing,
                    "filter": args.filter,
                    "limit": args.limit,
                    "started_utc": _utc_now(),
                    "run": manifest,
                    "probe_before": throughput_probe(),
                }
            )
        else:
            # A resumed run must still be measuring the same thing.
            before, now = meta["run"], manifest
            mismatches = [
                name
                for name, a, b in (
                    ("flags", meta["flags"], flags),
                    ("corpus", before["corpus"]["sha256"], now["corpus"]["sha256"]),
                    ("goldens", before["goldens_sha256"], now["goldens_sha256"]),
                    ("models", before["model_digests"], now["model_digests"]),
                )
                if a != b
            ]
            if mismatches:
                sys.exit(f"Cannot resume {gen_path}: {', '.join(mismatches)} changed.")
            write({"type": "resume", "utc": _utc_now(), "probe": throughput_probe()})

        # Error skips are retried on resume; intent skips are final.
        done = {r["id"] for r in records if r["type"] == "row"} | {
            r["id"] for r in records if r["type"] == "skip" and r["kind"] == "intent"
        }
        invoker = ServiceInvoker(routing=args.routing)
        watch = _PowerWatch()
        watch.start()
        todo = [g for g in goldens if g.id not in done]
        timed = 0
        for i, g in enumerate(todo, 1):
            _wait_for_ac(write, g.id)
            # A periodic probe catches the GPU slowing down mid-run (thermals,
            # power state), which a probe only at the start and end would miss.
            if timed and timed % _PROBE_EVERY == 0:
                write({"type": "probe", "utc": _utc_now(), "after": timed, "probe": throughput_probe()})
            skipped = False
            for attempt in range(1, 4):
                _wait_for_ac(write, g.id)
                error = None
                started = time.monotonic()
                try:
                    with telemetry.trace() as tr:
                        resp, chunks = invoker.invoke(g.question, flags, g.intent)
                except SkippedIntent as e:
                    write({"type": "skip", "kind": "intent", "id": g.id, "reason": str(e)})
                    skipped = True
                    break
                except Exception as e:  # noqa: BLE001 -- one bad question must not end the run
                    error = e
                ended = time.monotonic()
                slept = watch.suspended_during(started, ended)
                unplugged = watch.on_battery_during(started, ended)
                if not slept and not unplugged:
                    break
                # The timing is meaningless, and the GPU may come back from
                # sleep slower; record both and ask the question again.
                if slept:
                    write(
                        {
                            "type": "suspend", "utc": _utc_now(), "id": g.id, "attempt": attempt,
                            "suspended_seconds": round(slept, 1), "probe": throughput_probe(),
                        }
                    )
                else:
                    write(
                        {
                            "type": "battery", "utc": _utc_now(), "id": g.id, "attempt": attempt,
                            "battery_seconds": round(unplugged, 1),
                        }
                    )
            if skipped:
                continue
            if error is not None:
                write({"type": "skip", "kind": "error", "id": g.id, "reason": f"error: {error}"})
                continue
            timed += 1

            trace = tr.summary()
            write(
                {
                    "type": "row",
                    "id": g.id,
                    "demonstrates_feature": g.demonstrates_feature,
                    "intent": g.intent,
                    "question": g.question,
                    "answer": resp.answer,
                    "contexts": [c.text for c in chunks],
                    "ground_truth": ", ".join(g.golden_answer_keywords),
                    "actual_sources": resp.sources,
                    "golden_sources": g.golden_sources,
                    "forbidden_keywords": g.forbidden_keywords,
                    "route": resp.metadata.route,
                    "reflection_iterations": resp.metadata.reflection_iterations,
                    "reflection_score": resp.metadata.reflection_score,
                    "telemetry": trace,
                    # Non-zero only if every attempt overlapped a sleep or ran
                    # on battery; such a row's latency is excluded from the
                    # latency statistics.
                    "suspended_seconds": round(slept, 1),
                    "battery_seconds": round(unplugged, 1),
                    "generated_utc": _utc_now(),
                }
            )
            print(
                f"  [{args.profile}] generated {i}/{len(todo)} {g.id} "
                f"{trace['total_seconds']:.1f}s llm_calls={trace['llm_calls']}",
                file=sys.stderr,
            )

        _wait_for_ac(write)
        write({"type": "end", "finished_utc": _utc_now(), "probe_after": throughput_probe()})


def score_phase(args, flags: dict, gen_path: Path, out_path: Path, tag: str) -> None:
    records = _load_records(gen_path)
    meta = next((r for r in records if r["type"] == "meta"), None)
    end = next((r for r in records if r["type"] == "end"), None)
    if meta is None:
        sys.exit(f"No generation found at {gen_path}; run --phase generate first.")
    if end is None and not args.allow_partial:
        sys.exit(f"Generation at {gen_path} is incomplete; resume it or pass --allow-partial.")

    by_id: dict[str, dict] = {}
    for r in records:
        if r["type"] == "row":
            by_id[r["id"]] = {k: v for k, v in r.items() if k != "type"}
    rows = list(by_id.values())
    last_skip: dict[str, dict] = {}
    for r in records:
        if r["type"] == "skip":
            last_skip[r["id"]] = {"id": r["id"], "reason": r["reason"]}
    skipped = [s for i, s in last_skip.items() if i not in by_id]

    # Generation is comparatively cheap (minutes); scoring against a local
    # judge is the expensive, fragile part (hours, one judge call at a time --
    # see ragas_adapter.py's _score_one_sync). run_ragas() no longer routes
    # through Ragas's own evaluate()/Executor path at all -- that wedged
    # outright at scale (a 14B judge, 166 goldens): zero CPU in this process,
    # zero CPU in the Ollama server, zero open sockets between them, within
    # minutes of starting, before any per-call timeout had even elapsed.
    # ragas_adapter.run() now calls each metric directly instead. Scoring here
    # still happens in batches regardless, because that's cheap insurance
    # against a *future* stall from any cause: without it, nothing is written
    # to disk until the entire dataset is scored, so any hang -- Ragas's,
    # Ollama's, or the network's -- loses every row's score, not just the
    # stuck one. The checkpoint below means a stall costs at most one batch's
    # wall-clock time, not the whole run, and --resume picks up from it.
    checkpoint_path = gen_path.with_name(f".checkpoint_{args.profile}.json")
    scored_rows: list[dict] = []
    if checkpoint_path.exists():
        if not args.resume:
            sys.exit(f"{checkpoint_path} exists; pass --resume to continue scoring.")
        scored_rows = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    scored_ids = {r["id"] for r in scored_rows}
    remaining = [r for r in rows if r["id"] not in scored_ids]

    batch_size = 20
    for start in range(0, len(remaining), batch_size):
        batch = remaining[start : start + batch_size]
        metrics = run_ragas(batch)
        for row, m in zip(batch, metrics, strict=False):
            row["ragas_metrics"] = m
            row["forbidden_check"] = forbidden_keywords_check(
                row["answer"], row["forbidden_keywords"]
            )
            row["source_overlap"] = source_overlap(
                row["actual_sources"], row["golden_sources"]
            )
        scored_rows.extend(batch)
        checkpoint_path.write_text(json.dumps(scored_rows, indent=2, default=str))
        print(
            f"  [{args.profile}] scored {len(scored_rows)}/{len(rows)} "
            f"(checkpoint: {checkpoint_path})",
            file=sys.stderr,
        )
    order = {r["id"]: i for i, r in enumerate(rows)}
    rows = sorted(scored_rows, key=lambda r: order.get(r["id"], len(order)))

    # Stamp the judge into the result. A score is only comparable to another
    # score produced by the same instrument, so it has to travel with the run.
    judge = judge_from_settings()

    payload = {
        "profile": args.profile,
        "flags": meta["flags"],
        "tag": tag,
        "timestamp_utc": _utc_now(),
        "judge": {
            "model": judge.model,
            "embedding_model": judge.embedding_model,
            "base_url": judge.base_url or "openai",
        },
        "system_under_test": {
            "llm_model_answer": settings.llm_model_answer,
            "llm_model_grader": settings.llm_model_grader,
            "embedding_model": settings.embedding_model,
            "llm_base_url": settings.llm_base_url or "openai",
            "embedding_base_url": settings.embedding_base_url or "openai",
        },
        "filter": meta["filter"],
        "mode": args.mode,
        "routing": meta["routing"],
        "run": meta["run"],
        "generation": {
            "started_utc": meta["started_utc"],
            "finished_utc": end["finished_utc"] if end else None,
            "probe_before": meta["probe_before"],
            "probe_after": end["probe_after"] if end else None,
            "resumes": [r for r in records if r["type"] == "resume"],
            "probes": [r for r in records if r["type"] == "probe"],
            "suspends": [r for r in records if r["type"] == "suspend"],
            "battery": [r for r in records if r["type"] in ("battery", "power")],
            "source": str(gen_path),
        },
        "rows": rows,
        "skipped": skipped,
        "aggregate": aggregate(rows),
        "latency_cost": latency_cost(rows),
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, default=str))
    print_table(payload)
    print(f"\nWrote: {out_path}")

    # Only delete the checkpoint once the real output has landed successfully
    # -- if anything above raises, the checkpoint is what's left to recover
    # partial scores from.
    checkpoint_path.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Run Ragas eval harness")
    ap.add_argument(
        "--profile",
        required=True,
        choices=list(PROFILES.keys()),
        help="Flag profile to evaluate",
    )
    ap.add_argument(
        "--questions",
        default="eval/seed_questions.yaml",
        help="Path to seed questions YAML",
    )
    ap.add_argument(
        "--filter",
        default=None,
        help="Only run goldens with demonstrates_feature == FILTER (plus baseline)",
    )
    ap.add_argument(
        "--mode",
        default="service",
        choices=["service", "api"],
        help="Invocation mode",
    )
    ap.add_argument(
        "--phase",
        default="all",
        choices=["all", "generate", "score"],
        help="generate answers (timed), score them, or both",
    )
    ap.add_argument(
        "--tag",
        default=None,
        help="Run tag shared by every profile of one campaign (default: start time)",
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="Continue an interrupted generation or scoring for this tag",
    )
    ap.add_argument(
        "--allow-partial",
        action="store_true",
        help="Score a generation that did not finish",
    )
    ap.add_argument(
        "--routing",
        default="pinned",
        choices=["pinned", "router"],
        help="pinned: RAG goldens always take the RAG path; router: the LLM router decides",
    )
    ap.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only the first N goldens (smoke tests)",
    )
    ap.add_argument(
        "--output",
        default=None,
        help="Output JSON path (default: eval/results/<tag>_<profile>.json)",
    )
    args = ap.parse_args()
    if args.mode != "service":
        print("API mode not yet implemented (Phase B).", file=sys.stderr)
        sys.exit(1)

    flags = PROFILES[args.profile]
    goldens = load_goldens(args.questions)
    if args.filter:
        goldens = [
            g
            for g in goldens
            if g.demonstrates_feature in (args.filter, "baseline")
        ]
    if args.limit:
        goldens = goldens[: args.limit]

    tag = args.tag or f"{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%SZ}"
    gen_path = GEN_DIR / tag / f"{args.profile}.jsonl"
    out_path = Path(args.output) if args.output else Path(f"eval/results/{tag}_{args.profile}.json")

    if args.phase in ("all", "generate"):
        generate_phase(args, flags, goldens, gen_path)
    if args.phase in ("all", "score"):
        score_phase(args, flags, gen_path, out_path, tag)


if __name__ == "__main__":
    main()
