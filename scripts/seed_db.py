import argparse
import os
import random
import secrets
import time
from pathlib import Path

import psycopg2
from loguru import logger

from app.middleware.auth import hash_password

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/adv_rag")
MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), "..", "seed", "migrations")
DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "seed", "docs")

# Optional demo accounts, created only when --demo-users is passed. Passwords are
# generated per run and printed once — never hardcoded, since an admin account with
# a known password on a reachable instance is a live hole.
DEMO_USER_SPECS = [
    ("agent@demo.local", False),
    ("admin@demo.local", True),
]

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".html", ".htm", ".txt", ".md"}
SAMPLE_SEED = 42



def _collect_files(subdir: str) -> list[Path]:
    root = Path(DOCS_DIR) / subdir
    if not root.exists():
        return []
    return sorted(
        p for p in root.rglob("*")
        if p.is_file()
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
        and p.name != ".gitkeep"
    )

def _select_corpus(noise_sample_size: int | str) -> tuple[list[Path], list[Path]]:
    true_files = _collect_files("true_data")
    all_noisy = _collect_files("noisy_data")

    legacy_files = [
        p for p in Path(DOCS_DIR).iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
        and p.name != ".gitkeep"
    ]

    if legacy_files:
        logger.info("Found {} legacy top-level docs (treating as true signal)", len(legacy_files))

    true_files = legacy_files + true_files

    if noise_sample_size == "all":
        noisy_files = all_noisy
    else:
        n = int(noise_sample_size)
        if n <= 0 or n >= len(all_noisy):
            noisy_files = all_noisy if n > 0 else []

        else:
            rng = random.Random(SAMPLE_SEED)
            noisy_files = rng.sample(all_noisy, n)
            noisy_files.sort()
    return true_files, noisy_files


def seed_docs(noise_sample_size: int | str = 150) -> dict:
    from app.models import RetrievedChunk
    from app.services.document_processor import DocumentProcessor
    from app.services.embedding_service import embed_texts
    from app.services.vector_store import ensure_collection, upsert_chunks

    # Up front and outside the per-file try/except below, so a dimension
    # mismatch after an EMBEDDING_MODEL change stops the run instead of being
    # counted as 150 individually "failed" documents.
    ensure_collection()

    processor = DocumentProcessor()
    true_files, noisy_files = _select_corpus(noise_sample_size)
    total = len(true_files) + len(noisy_files)

    logger.info("=" * 60)
    logger.info("INGESTION PLAN")
    logger.info("  true_data  : {} files (full signal)", len(true_files))
    logger.info("  noisy_data : {} files (sample={})", len(noisy_files), noise_sample_size)
    logger.info("  total      : {} files", total)
    logger.info("=" * 60)


    if total == 0:
        logger.warning("No files found to ingest — did you run `make seed-data`?")
        return {"true_ingested": 0, "noisy_ingested": 0, "failed": 0, "chunks": 0}

    counters = {"true_ingested": 0, "noisy_ingested": 0, "failed": 0, "chunks": 0}
    t0 = time.time()


    for idx, src in enumerate(true_files, start=1):
        _ingest_one(processor, src, idx, total, counters, embed_texts, upsert_chunks, RetrievedChunk)
        if counters["chunks"] > 0 and idx == len(true_files):
            logger.info("All {} true (signal) files done", len(true_files))

    for jdx, src in enumerate(noisy_files, start=1):
        idx = len(true_files) + jdx
        _ingest_one(processor, src, idx, total, counters, embed_texts, upsert_chunks, RetrievedChunk)

    elapsed = time.time() - t0
    logger.info("=" * 60)
    logger.info("INGESTION COMPLETE in {:.1f} min", elapsed / 60)
    logger.info("  true_data ingested  : {}", counters["true_ingested"])
    logger.info("  noisy_data ingested : {}", counters["noisy_ingested"])
    logger.info("  failed (skipped)    : {}", counters["failed"])
    logger.info("  total chunks upserted: {}", counters["chunks"])
    logger.info("=" * 60)

    return counters


def _ingest_one(processor, src: Path, idx: int, total: int, counters: dict,
                embed_texts_fn, upsert_chunks_fn, RetrievedChunk) -> None:
    # _ingest_one is a top-level function called by seed_docs(), not nested
    # inside it, so seed_docs()'s local import of DocumentProcessor does not
    # put this name in scope here — it needs its own import.
    from app.services.document_processor import cap_noise_chunks

    label = "true" if "true_data" in str(src) else "noisy"
    logger.info("[{}/{}] start {} {}", idx, total, label, src.name)
    try:
        # Noise PDFs bypass Docling's layout pipeline — see
        # DocumentProcessor.process_pdf_text_only for why. Signal documents and
        # the handful of non-PDF noise files keep the full pipeline.
        if label == "noisy" and src.suffix.lower() == ".pdf":
            chunks_meta = processor.process_pdf_text_only(str(src))
        else:
            chunks_meta = processor.process_document(str(src))
        if label == "noisy":
            # Applied here rather than inside each extraction method, so it
            # covers every noise file type uniformly (.pdf, .html, .docx, .txt)
            # instead of only the PDF fast-path.
            chunks_meta = cap_noise_chunks(chunks_meta)
        if not chunks_meta:
            logger.warning("[{}/{}] {} {} → 0 chunks (skipped)", idx, total, label, src.name)
            counters["failed"] += 1
            return
        chunks = [RetrievedChunk(text=c["text"], source=c["source"]) for c in chunks_meta]
        texts = [c.text for c in chunks]
        embeddings = embed_texts_fn(texts)
        upsert_chunks_fn(chunks, embeddings)
        counters["chunks"] += len(chunks)
        counters[f"{label}_ingested"] += 1
        if idx % 10 == 0 or idx == total:
            logger.info("  [{}/{}] progress — {} chunks so far",idx, total, counters["chunks"])

    except Exception as exc:  # noqa: BLE001
        logger.warning("[{}/{}] FAILED {} {}: {}", idx, total, label, src.name, type(exc).__name__)
        counters["failed"] += 1


def run_migrations(conn: psycopg2.extensions.connection) -> None:
    cur = conn.cursor()
    files = sorted([f for f in os.listdir(MIGRATIONS_DIR) if f.endswith(".sql")])
    for filename in files:
        path = os.path.join(MIGRATIONS_DIR, filename)
        with open(path) as f:
            sql = f.read()
        logger.info("Running migration: {}", filename)
        cur.execute(sql)
    conn.commit()
    cur.close()

def seed_users(conn: psycopg2.extensions.connection, *, reset_existing: bool = False) -> None:
    """Create the demo accounts with freshly generated passwords.

    Existing accounts are left alone unless reset_existing is set, so re-running
    the seeder cannot silently roll a password back to a known value.
    """
    cur = conn.cursor()
    created: list[tuple[str, str, bool]] = []
    skipped: list[str] = []

    for username, is_admin in DEMO_USER_SPECS:
        password = secrets.token_urlsafe(18)
        password_hash = hash_password(password)
        conflict = (
            "DO UPDATE SET password_hash = EXCLUDED.password_hash, "
            "is_admin = EXCLUDED.is_admin"
            if reset_existing
            else "DO NOTHING"
        )
        cur.execute(
            "INSERT INTO users (username, password_hash, is_admin) "
            "VALUES (%s, %s, %s) ON CONFLICT (username) " + conflict + " RETURNING id",
            (username, password_hash, is_admin),
        )
        if cur.fetchone() is None:
            skipped.append(username)
        else:
            created.append((username, password, is_admin))

    conn.commit()
    cur.close()

    for username in skipped:
        logger.info("Demo user {} already exists — left unchanged", username)
    if created:
        logger.warning("Demo credentials (shown once, not stored anywhere):")
        for username, password, is_admin in created:
            logger.warning("  {}  {}  (admin={})", username, password, is_admin)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed DB + ingest documents")
    parser.add_argument(
        "--no-ingest", action="store_true",
        help="Run migrations + users only; skip vector-store ingestion",
    )
    parser.add_argument(
        "--demo-users", action="store_true",
        help="Create demo accounts with generated passwords (printed once)",
    )
    parser.add_argument(
        "--reset-demo-passwords", action="store_true",
        help="With --demo-users, also reset passwords on accounts that already exist",
    )
    parser.add_argument(
        "--noise-sample", default="150",
        help="Number of noisy docs to sample (default 150). Use 0 or 'all'.",
    )
    args = parser.parse_args()

    logger.info("Connecting to database...")
    conn = psycopg2.connect(DATABASE_URL)
    logger.info("Running migrations...")
    run_migrations(conn)
    if args.demo_users:
        logger.info("Seeding demo users...")
        seed_users(conn, reset_existing=args.reset_demo_passwords)
    else:
        logger.info("Skipping demo users (pass --demo-users to create them).")
    conn.close()
    logger.info("DB seeding done.")

    if args.no_ingest:
        logger.info("--no-ingest set; skipping doc ingestion.")
        return

    # Parse noise-sample arg (int or 'all')
    noise_arg: int | str = args.noise_sample
    if noise_arg != "all":
        try:
            noise_arg = int(noise_arg)
        except ValueError:
            raise SystemExit(
                f"--noise-sample must be int or 'all', got {noise_arg!r}"
            ) from None

    seed_docs(noise_sample_size=noise_arg)

if __name__ == "__main__":
    main()
