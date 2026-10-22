"""Run every ablation profile under one tag, then analyse them together.

    uv run python -m eval.campaign --tag 20261022-protocol

All profiles are generated before any is scored. That keeps the timed phase
in one stretch with nothing else on the GPU, and freezes every answer early;
scoring, the slow part, then runs profile by profile in the order below, so
the 2x2 hybrid/rerank comparison completes first.

Safe to re-run with the same tag: finished steps are skipped and interrupted
ones resume from their last saved question or batch. Each step runs in its own
process, logged to eval/results/gen/<tag>/logs/.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from eval.run_ragas import GEN_DIR

ORDER = [
    "naive",
    "hybrid",
    "dense+rerank",
    "hybrid+rerank",
    "hybrid+rerank+hyde",
    "hybrid+rerank+crag",
    "hybrid+rerank+self_rag",
    "all",
]


def _keep_awake() -> None:
    """Stop Windows sleeping while this process runs; released when it exits."""
    if sys.platform == "win32":
        import ctypes

        es_continuous, es_system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)


def _detach(run_dir: Path) -> None:
    """Re-run this command in a process that outlives the terminal that started it.

    Terminals and agent sessions on Windows often run their children inside a
    job object that is killed when they close; the first campaign died that
    way mid-run. CREATE_BREAKAWAY_FROM_JOB starts the driver outside it.
    """
    argv = [a for a in sys.argv[1:] if a != "--detach"]
    run_dir.mkdir(parents=True, exist_ok=True)
    flags = 0
    if sys.platform == "win32":
        flags = 0x01000000 | 0x00000008 | 0x00000200  # breakaway, detached, new group
    log = (run_dir / "driver.log").open("a", encoding="utf-8")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "eval.campaign", *argv],
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        env=env, creationflags=flags, start_new_session=sys.platform != "win32",
    )
    (run_dir / "driver.pid").write_text(str(proc.pid), encoding="ascii")
    print(f"campaign started, PID {proc.pid}; progress: {run_dir / 'campaign.log'}")


def _generated(tag: str, profile: str) -> bool:
    path = GEN_DIR / tag / f"{profile}.jsonl"
    if not path.exists():
        return False
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        if line.strip():
            try:
                return json.loads(line).get("type") == "end"
            except json.JSONDecodeError:
                return False
    return False


def _scored(tag: str, profile: str) -> bool:
    return Path(f"eval/results/{tag}_{profile}.json").exists()


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate, score and analyse every profile")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--profiles", default=",".join(ORDER))
    ap.add_argument("--limit", type=int, default=None, help="First N goldens only (smoke tests)")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument(
        "--replicate", action="append", default=[], metavar="PROFILE=PATH",
        help="Passed to eval.analyze: an earlier run to check agreement against",
    )
    ap.add_argument(
        "--detach", action="store_true",
        help="Start the campaign in its own process, outside this terminal's job, and return",
    )
    args = ap.parse_args()
    profiles = [p.strip() for p in args.profiles.split(",") if p.strip()]
    run_dir = GEN_DIR / args.tag

    if args.detach:
        _detach(run_dir)
        return

    _keep_awake()
    log_dir = run_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    status_path = run_dir / "campaign.log"

    # The manifest records the git commit, but a campaign may run on
    # uncommitted code; keep the exact source that produced these results.
    # A restart on changed code gets its own snapshot beside the earlier one.
    sources = sorted([*Path("app").rglob("*.py"), *Path("eval").glob("*.py")])
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()[:12]
    if not any(run_dir.glob(f"code_snapshot*{digest}*.zip")):
        name = "code_snapshot.zip" if not any(run_dir.glob("code_snapshot*.zip")) else ""
        name = name or f"code_snapshot_{datetime.datetime.now():%Y%m%dT%H%M%S}_{digest}.zip"
        with zipfile.ZipFile(run_dir / name, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sources:
                zf.write(path)
            zf.writestr("SOURCE_SHA256", digest)

    def status(msg: str) -> None:
        line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
        print(line, flush=True)
        with status_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    # Child output goes to log files, where Windows would otherwise default to
    # cp1252 and crash on the first non-Latin-1 character printed.
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    status(f"campaign {args.tag}: {', '.join(profiles)}")
    failed: list[str] = []
    for phase, done in (("generate", _generated), ("score", _scored)):
        for profile in profiles:
            if phase == "score" and not _generated(args.tag, profile):
                status(f"skip scoring {profile}: generation incomplete")
                continue
            for attempt in range(1, args.retries + 2):
                if done(args.tag, profile):
                    break
                status(f"{phase} {profile} (attempt {attempt})")
                cmd = [
                    sys.executable, "-m", "eval.run_ragas",
                    "--profile", profile, "--tag", args.tag,
                    "--phase", phase, "--resume",
                ]
                if args.limit:
                    cmd += ["--limit", str(args.limit)]
                start = time.monotonic()
                with (log_dir / f"{phase}_{profile}.log").open("a", encoding="utf-8") as log:
                    code = subprocess.run(
                        cmd, stdout=log, stderr=subprocess.STDOUT, env=env
                    ).returncode
                status(f"{phase} {profile} exited {code} after {(time.monotonic() - start) / 60:.1f} min")
                if code != 0 and attempt <= args.retries:
                    time.sleep(60)
            if not done(args.tag, profile):
                failed.append(f"{phase} {profile}")

    cmd = [sys.executable, "-m", "eval.analyze", "--tag", args.tag]
    for spec in args.replicate:
        cmd += ["--replicate", spec]
    with (log_dir / "analyze.log").open("a", encoding="utf-8") as log:
        code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env).returncode
    status(f"analysis exited {code}: eval/results/analysis/{args.tag}.md")
    status("FAILED: " + "; ".join(failed) if failed else "DONE")
    sys.exit(1 if failed or code else 0)


if __name__ == "__main__":
    main()
