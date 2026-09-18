import re
from pathlib import Path

import pypdfium2 as pdfium
from docling.chunking import HybridChunker
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from loguru import logger

# Window size for the noise-corpus fast path, matched to the chunk-length
# distribution HybridChunker produces over the whole signal corpus (min 9 /
# median 848 / max 1283 chars). Retrieval likelihood correlates with chunk
# length, so noise chunks systematically shorter than signal chunks would tilt
# every dense-vs-hybrid comparison the ablation is meant to measure.
_TEXT_CHUNK_CHARS = 850
_TEXT_CHUNK_OVERLAP = 100

# Per-document chunk cap for the noise corpus. The 95/5 noise-to-signal ratio in
# the design is stated in *documents*, but retrieval operates on chunks, and a
# noise document (a full academic paper) yields far more chunks than a signal
# document (one docs page): uncapped, the 812 noise PDFs produce ~148k chunks
# against the signal corpus's 1488, burying signal at ~1% rather than 5%. This
# cap holds the chunk-level ratio at the documented 5% while keeping every noise
# document represented, so document-level diversity is unchanged.
_NOISE_MAX_CHUNKS_PER_DOC = 40
_WHITESPACE_RE = re.compile(r"\s+")


def _window_text(text: str, source: str) -> list[dict]:
    """Split raw extracted text into overlapping windows on word boundaries."""
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if not text:
        return []

    chunks: list[dict] = []
    start = 0
    stride = _TEXT_CHUNK_CHARS - _TEXT_CHUNK_OVERLAP
    while start < len(text):
        end = start + _TEXT_CHUNK_CHARS
        if end < len(text):
            # Back off to the last space so windows never split mid-word.
            space = text.rfind(" ", start, end)
            if space > start:
                end = space
        piece = text[start:end].strip()
        if piece:
            chunks.append({"text": piece, "source": source})
        if end >= len(text):
            break
        start = max(end - _TEXT_CHUNK_OVERLAP, start + stride)
    return chunks


class DocumentProcessor:
    def __init__(self):
        pipeline_options = PdfPipelineOptions()
        # OCR off. Docling defaults do_ocr=True, which rasterises every page and
        # runs RapidOCR over it. This corpus is digital-text PDFs (kubernetes.io
        # exports and academic papers), so OCR recovers nothing — every page
        # logged "RapidOCR returned empty result!" — while costing 15-30 minutes
        # per document and, on a 35-page slide deck, aborting the whole process
        # with a native std::bad_alloc that no per-file except block can catch.
        pipeline_options.do_ocr = False
        # Not MPS: that exists only on Apple Silicon, and the Docker image installs
        # CPU-only torch. Fall back to CPU if this docling version has no AUTO.
        pipeline_options.accelerator_options = AcceleratorOptions(
            num_threads=8,
            device=getattr(AcceleratorDevice, "AUTO", AcceleratorDevice.CPU),
        )
        self.converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
        )
        self.chunker = HybridChunker()

    def process_document(self, file_path: str) -> list[dict]:
        result = self.converter.convert(file_path)
        doc = result.document
        chunk_iter = self.chunker.chunk(doc)

        chunks = []
        source_name = Path(file_path).name

        for chunk in chunk_iter:
            meta = {"text": chunk.text, "source": source_name}
            if hasattr(chunk, "meta") and hasattr(chunk.meta, "doc_items"):
                items = chunk.meta.doc_items
                if items and hasattr(items[0], "prov") and items[0].prov:
                    meta["page_number"] = items[0].prov[0].page_no
            chunks.append(meta)
        logger.info("Processed {} chunks from {}", len(chunks), file_path)
        return chunks

    def process_pdf_text_only(self, file_path: str) -> list[dict]:
        """Raw text extraction for the noise corpus — no layout pipeline.

        Docling averages ~450s per PDF on this hardware (worst case 43 min on a
        400-page manual) and aborts the whole process with a native
        std::bad_alloc on very long documents, which no per-file except block
        can catch. pypdfium2 averages 0.06s. The noise corpus exists only to
        occupy vector space with topically-unrelated text, so reading order,
        table structure and page provenance buy nothing there. The signal
        corpus keeps the full Docling pipeline, where extraction quality
        actually moves the retrieval metrics.
        """
        source_name = Path(file_path).name
        doc = pdfium.PdfDocument(file_path)
        try:
            pages = [doc[i].get_textpage().get_text_range() for i in range(len(doc))]
        finally:
            doc.close()
        chunks = _window_text("\n".join(pages), source_name)
        logger.info("Processed {} chunks from {} (text-only)", len(chunks), file_path)
        return chunks


def cap_noise_chunks(chunks: list[dict]) -> list[dict]:
    """Truncate a noise document to _NOISE_MAX_CHUNKS_PER_DOC chunks.

    Applied by the seeder to every noise file regardless of extraction path
    (PDF fast-path or the full Docling pipeline for .html/.docx/.txt), so a
    long fetched HTML page can't repeat the pre-cap bug where uncapped noise
    chunks buried signal at ~1% instead of the designed 5%.
    """
    return chunks[:_NOISE_MAX_CHUNKS_PER_DOC]
