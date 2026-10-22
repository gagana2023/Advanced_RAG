from __future__ import annotations

# naive / hybrid / dense+rerank / hybrid+rerank form a 2x2 design (retrieval
# mode x reranking), so each factor's effect can be separated from the other.
# Each "hybrid+rerank+<x>" profile adds exactly one technique to hybrid+rerank;
# "all" turns all three on together.
PROFILES: dict[str, dict] = {
    "naive":{
        "search_mode": "dense",
        "enable_hyde": False,
        "enable_rerank": False,
        "enable_crag": False,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "sparse_only": {
        "search_mode": "sparse",
        "enable_hyde": False,
        "enable_rerank": False,
        "enable_crag": False,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "hybrid": {
        "search_mode": "hybrid",
        "enable_hyde": False,
        "enable_rerank": False,
        "enable_crag": False,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "dense+rerank": {
        "search_mode": "dense",
        "enable_hyde": False,
        "enable_rerank": True,
        "enable_crag": False,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "hybrid+rerank": {
        "search_mode": "hybrid",
        "enable_hyde": False,
        "enable_rerank": True,
        "enable_crag": False,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "hybrid+rerank+hyde": {
        "search_mode": "hybrid",
        "enable_hyde": True,
        "enable_rerank": True,
        "enable_crag": False,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "hybrid+rerank+crag": {
        "search_mode": "hybrid",
        "enable_hyde": False,
        "enable_rerank": True,
        "enable_crag": True,
        "enable_self_reflective": False,
        "top_k": 5,
    },
    "hybrid+rerank+self_rag": {
        "search_mode": "hybrid",
        "enable_hyde": False,
        "enable_rerank": True,
        "enable_crag": False,
        "enable_self_reflective": True,
        "top_k": 5,
    },
    "all": {
        "search_mode": "hybrid",
        "enable_hyde": True,
        "enable_rerank": True,
        "enable_crag": True,
        "enable_self_reflective": True,
        "top_k": 5,
    },
}
