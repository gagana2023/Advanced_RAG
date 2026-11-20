# Notebooks

Standalone walkthroughs of the retrieval techniques used in `app/`, each stripped down to
the minimum needed to see the mechanism work.

| Notebook | Technique |
|---|---|
| `hybrid_search.ipynb` | Dense + sparse retrieval fused with Reciprocal Rank Fusion |
| `reranker.ipynb` | Cross-encoder reranking of dense candidates |
| `crag.ipynb` | Corrective RAG — relevance grading with an external-source fallback |
| `srag.ipynb` | Self-RAG — reflect, refine, retry |
| `text2sql.ipynb` | Text2SQL with a SELECT-only guard, as a LangGraph |

## Deliberately self-contained

Each notebook repeats its own preamble — imports, a small inline corpus, `dense_search`,
`answer_with_context` — rather than importing from a shared module. That duplication is
intentional: any one notebook can be opened and run top to bottom on its own. They are
illustrations, not the implementation. The real pipeline lives in `app/services/`, backed by
Qdrant rather than an in-memory list.

## Running them

```bash
export OPENAI_API_KEY=...        # required; each notebook raises without it
uv run jupyter lab
```

They call the OpenAI API directly and cost a small amount per run. `OPENAI_CHAT_MODEL`
overrides the default (`gpt-4o-mini`).

## Committing changes

**Outputs are stripped before commit.** Executed notebooks carry embedded PNGs, memory
addresses, and execution counters that make diffs unreadable and can leak whatever was in
the kernel. Clear all outputs before staging, or install a filter that does it:

```bash
uv run pip install nbstripout
uv run nbstripout --install --attributes .gitattributes
```
