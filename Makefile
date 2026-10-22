.PHONY: help install sync seed seed-docs seed-demo-users api streamlit check-redis check-search check-llm check-embeddings reindex calibrate-judge \
        eval eval-baseline eval-hybrid eval-rerank eval-hyde eval-crag eval-all eval-campaign eval-analyze \
        test lint format


help:
	@echo "ADV RAG — Available commands"
	@echo ""
	@echo "  make install          — create venv & install all deps (one-time)"
	@echo "  make sync             — sync deps with pyproject.toml"
	@echo "  make seed             — run migrations, then ingest seed/docs into Qdrant"
	@echo "  make seed-docs        — ingest documents only (skip migrations)"
	@echo "  make seed-demo-users  — create demo accounts with generated passwords"
	@echo "  make check-redis      — verify the Redis backend supports every command used"
	@echo "  make check-search     — verify the web-search backend returns usable results"
	@echo "  make check-llm        — verify the chat backend: JSON mode, usage, context size"
	@echo "  make check-embeddings — verify embedding dims match the Qdrant collection"
	@echo "  make reindex          — recreate the collection & re-ingest (after a model change)"
	@echo "  make calibrate-judge  — compare the configured eval judge against OpenAI"
	@echo "  make api              — start FastAPI backend (:8000)"
	@echo "  make streamlit        — start Streamlit UI (:8501)"
	@echo "  make eval             — run the complete 288-question ablation campaign"
	@echo "  make eval-campaign TAG=x — every profile, same 288 questions, latency + cost"
	@echo "  make eval-analyze TAG=x  — quality, 2x2 effects and cost tables for a campaign"
	@echo "  make test             — run pytest"
	@echo "  make lint             — run ruff check"
	@echo "  make format           — run ruff format"


install:
	uv python pin 3.12
	uv venv --python 3.12
	uv sync --extra dev

sync:
	uv sync --extra dev

seed:
	uv run python scripts/seed_db.py

seed-docs:
	uv run python -c "from scripts.seed_db import seed_docs; seed_docs()"

seed-demo-users:
	uv run python scripts/seed_db.py --no-ingest --demo-users

check-redis:
	uv run python scripts/check_redis.py

check-search:
	uv run python scripts/check_search.py

check-llm:
	uv run python scripts/check_llm.py

check-embeddings:
	uv run python scripts/check_embeddings.py

reindex:
	uv run python scripts/reindex.py

calibrate-judge:
	uv run python scripts/calibrate_judge.py

api:
	uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

streamlit:
	uv run streamlit run scripts/streamlit_app.py


eval-baseline:
	uv run python -m eval.run_ragas --profile naive

eval-hybrid:
	uv run python -m eval.run_ragas --profile hybrid

eval-rerank:
	uv run python -m eval.run_ragas --profile hybrid+rerank

eval-hyde:
	uv run python -m eval.run_ragas --profile hybrid+rerank+hyde --filter hyde

eval-crag:
	uv run python -m eval.run_ragas --profile hybrid+rerank+crag --filter crag

eval-all:
	uv run python -m eval.run_ragas --profile all

eval: eval-campaign

TAG ?= $(shell date -u +%Y%m%d)-protocol

eval-campaign:
	uv run python -m eval.campaign --tag $(TAG)

eval-analyze:
	uv run python -m eval.analyze --tag $(TAG)


test:
	uv run pytest tests/ -v

lint:
	uv run ruff check .

format:
	uv run ruff format .
