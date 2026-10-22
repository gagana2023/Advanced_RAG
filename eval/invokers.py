from __future__ import annotations

from abc import ABC, abstractmethod

from app.config import settings
from app.models import ChatResponse, RetrievedChunk
from app.services.rag_service import run_rag_path, run_rag_with_trace_no_cache
from app.services.web_search import web_search_configured


class SkippedIntent(Exception):
    pass

class Invoker(ABC):

    @abstractmethod
    def invoke(
        self, question: str, flags: dict, intent: str
    ) -> tuple[ChatResponse, list[RetrievedChunk]]:
        ...


class ServiceInvoker(Invoker):
    SUPPORTED_INTENTS = {"rag", "web_fallback"}

    def __init__(self, routing: str = "pinned") -> None:
        # "pinned" sends every supported golden straight down the RAG path;
        # "router" reproduces the pre-October behaviour, where the LLM intent
        # router could send a RAG golden to the SQL or combined path.
        if routing not in ("pinned", "router"):
            raise ValueError(f"unknown routing {routing!r}")
        self.routing = routing

    def invoke(
        self, question: str, flags: dict, intent: str
    ) -> tuple[ChatResponse, list[RetrievedChunk]]:
        if intent not in self.SUPPORTED_INTENTS:
            raise SkippedIntent(f"intent={intent} not supported in service mode")

        if intent == "web_fallback" and not web_search_configured():
            raise SkippedIntent(
                f"web_search_unset: WEB_SEARCH_BACKEND={settings.web_search_backend!r} "
                "is not configured"
            )

        if self.routing == "pinned":
            return run_rag_path(question, flags)
        return run_rag_with_trace_no_cache(question, flags)
