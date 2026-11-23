"""Upload, index and answer operations shared by the demonstration UI."""

from collections.abc import Callable, Sequence
from hashlib import sha256
from heapq import nlargest
from itertools import islice
from math import hypot, isfinite, sumprod
from os import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import TypedDict

from answers.application import AnsweredAnswer, AnswerError, answer_question
from demo.models import DemoLanguageModel, LexicalEncoder, generation_models
from demo.openrouter import FREE_EMBEDDINGS, OpenRouterEncoder, OpenRouterKeys
from demo.store import DemoStore, Document, IndexedChunk
from ingestion.chunks import chunk_document, normalize_for_search
from ingestion.embeddings import MODEL_REVISION, E5Encoder, EmbeddingError
from ingestion.pdf import ExtractedDocument, PdfError, extract_pdf
from retrieval.service import Embedder, SearchHit

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PAGES = 80
MAX_EXTRACTED_CHARS = 500_000
MAX_DOCUMENTS = 30
MAX_CHUNKS = 384
MAX_QUESTION_CHARS = 800
TOP_K = 5
_MODEL_KEYS = {
    "lexical": "lexical:v1",
    "e5": f"e5:{MODEL_REVISION}:v1",
    **{
        model: f"openrouter:{model}:{dimensions}:v1"
        for model, dimensions in FREE_EMBEDDINGS.items()
    },
}
type Progress = Callable[[str], None]


class DemoError(ValueError):
    """A user-facing error with a stable code."""

    def __init__(self, message: str, code: str = "invalid_request") -> None:
        super().__init__(message)
        self.code = code


class DocumentView(TypedDict):
    id: str
    name: str
    pages: int


class IndexPreview(TypedDict):
    chunks: int
    dimensions: int
    excerpt: str
    vector: list[float]
    cached: bool


class UploadResult(DocumentView):
    preview: IndexPreview


class CitationView(TypedDict):
    document_id: str
    document_name: str
    page_number: int
    chunk_id: str
    excerpt: str


class HitView(CitationView):
    score: float


class QueryPreview(TypedDict):
    dimensions: int
    vector: list[float]
    hits: list[HitView]


class AskResult(TypedDict):
    answer: str
    insufficient_evidence: bool
    citations: list[CitationView]
    preview: QueryPreview


def _document_view(document: Document) -> DocumentView:
    return {"id": document.id, "name": document.name, "pages": document.pages}


def _unit_vector(vector: Sequence[float]) -> list[float]:
    length = hypot(*vector)
    if not isfinite(length):
        raise DemoError(
            "Embedding model returned an invalid vector.", "embedding_failed"
        )
    if length == 0:
        return list(vector)
    return [value / length for value in vector]


def _sample(vector: Sequence[float]) -> list[float]:
    # Feature hashes are sparse. Pick an actual contiguous region with a signal.
    if not vector:
        return []
    peak = max(range(len(vector)), key=lambda offset: abs(vector[offset]))
    start = max(0, min(peak - 3, len(vector) - 8))
    return [round(value, 4) for value in vector[start : start + 8]]


def _local_pdf(path: Path) -> ExtractedDocument:
    try:
        return extract_pdf(
            path, max_pages=MAX_PAGES, max_text_chars=MAX_EXTRACTED_CHARS
        )
    except PdfError as exc:
        descriptions = {
            "encrypted_pdf": "Password-protected PDFs are unsupported.",
            "ocr_required": "This PDF needs OCR before its text can be indexed.",
            "empty_pdf": "This PDF has no extractable text.",
            "page_limit": f"Choose a PDF with at most {MAX_PAGES} pages.",
            "extracted_text_limit": "This PDF exceeds the demo's extracted text limit.",
        }
        raise DemoError(
            descriptions.get(exc.kind, "The PDF could not be opened."), exc.kind
        ) from exc


class DemoService:
    """Single-user workspace backed by a directory and SQLite."""

    def __init__(self, root: Path) -> None:
        self._store = DemoStore(root)
        self._openrouter = OpenRouterKeys()
        self._providers = generation_models(self._openrouter)
        self._encoders: dict[str, Embedder] = {"lexical": LexicalEncoder()}
        self._writes = Lock()
        self._load = Lock()

    def models(self) -> dict[str, list[dict[str, str]]]:
        return {
            "embedding": [
                {"id": "lexical", "label": "Local lexical · offline"},
                {"id": "e5", "label": "Multilingual E5 Small"},
                *[
                    {"id": model, "label": model}
                    for model in FREE_EMBEDDINGS
                    if self._openrouter.available()
                ],
            ],
            "generation": [
                {
                    "id": identifier,
                    "label": "Evidence excerpts · offline"
                    if identifier == "extractive"
                    else identifier,
                }
                for identifier in self._providers
            ],
        }

    def add_openrouter_key(self, key: str) -> None:
        with self._load:
            try:
                self._openrouter.add(key.strip())
                self._providers = generation_models(self._openrouter)
            except ValueError as exc:
                raise DemoError(
                    "Could not add the OpenRouter key.", "openrouter_key_invalid"
                ) from exc

    def documents(self) -> list[DocumentView]:
        return [_document_view(document) for document in self._store.documents()]

    def pdf_path(self, document_id: str) -> Path:
        document = self._store.document(document_id)
        if document is not None:
            path = self._store.pdf_path(document)
            if path.is_file():
                return path
        raise DemoError("PDF not found.", "document_not_found")

    def _encoder(self, model: str) -> Embedder:
        if model not in _MODEL_KEYS:
            raise DemoError("Choose an available embedding model.", "unknown_model")
        if model in FREE_EMBEDDINGS:
            if not self._openrouter.available():
                raise DemoError(
                    "Add an OpenRouter API key first.", "embedding_unavailable"
                )
            return OpenRouterEncoder(model, self._openrouter)
        with self._load:
            if model not in self._encoders:
                try:
                    self._encoders[model] = E5Encoder.load()
                except EmbeddingError as exc:
                    raise DemoError(
                        "E5 is unavailable. Check its model cache or select the offline model.",
                        "embedding_unavailable",
                    ) from exc
            return self._encoders[model]

    def upload(
        self, name: str, data: bytes, embedding: str, progress: Progress
    ) -> UploadResult:
        if not data:
            raise DemoError("Choose a nonempty PDF.", "invalid_pdf")
        if len(data) > MAX_PDF_BYTES:
            raise DemoError("Choose a PDF of at most 10 MiB.", "file_limit")
        if embedding not in _MODEL_KEYS:
            raise DemoError("Choose an available embedding model.", "unknown_model")
        clean_name = "".join(
            char for char in name.replace("\\", "/").rsplit("/", 1)[-1] if char >= " "
        )
        clean_name = clean_name.strip()[:160] or "document.pdf"
        document_id = sha256(data).hexdigest()
        model_key = _MODEL_KEYS[embedding]
        with self._writes:
            existing = self._store.document(document_id)
            if existing:
                index, cached = self._ensure_index(existing, embedding, progress)
                document = existing
            else:
                if len(self._store.documents()) >= MAX_DOCUMENTS:
                    raise DemoError("The demo library is full.", "library_limit")
                progress("extract")
                with TemporaryDirectory(dir=self._store.root) as directory:
                    temporary_pdf = Path(directory) / "upload.pdf"
                    temporary_pdf.write_bytes(data)
                    parsed = _local_pdf(temporary_pdf)
                    document = Document(
                        parsed.document_id,
                        clean_name,
                        len(parsed.pages) + len(parsed.skipped_pages),
                    )
                    index = self._build_index(document, parsed, embedding, progress)
                    progress("index")
                    permanent_pdf = self._store.pdf_path(document)
                    if not permanent_pdf.exists():
                        replace(temporary_pdf, permanent_pdf)
                    try:
                        self._store.save(document, model_key, index)
                    except Exception:
                        if self._store.document(document.id) is None:
                            permanent_pdf.unlink(missing_ok=True)
                        raise
                    cached = False
        progress("done")
        first = index[0]
        return {
            **_document_view(document),
            "preview": {
                "chunks": len(index),
                "dimensions": len(first.vector),
                "excerpt": first.chunk.excerpt[:350],
                "vector": _sample(first.vector),
                "cached": cached,
            },
        }

    def _build_index(
        self,
        document: Document,
        parsed: ExtractedDocument,
        model: str,
        progress: Progress,
    ) -> list[IndexedChunk]:
        encoder = self._encoder(model)
        parsed = ExtractedDocument(
            document.id, document.name, parsed.pages, parsed.skipped_pages
        )
        progress("chunk")
        chunks = list(
            islice(chunk_document(parsed, encoder.count_passage_tokens), MAX_CHUNKS + 1)
        )
        if not chunks or len(chunks) > MAX_CHUNKS:
            raise DemoError(
                "The PDF has no searchable text or exceeds the chunk limit.",
                "chunk_limit",
            )
        progress("embed")
        try:
            vectors = encoder.embed_passages([chunk.search_text for chunk in chunks])
            return [
                IndexedChunk(chunk, _unit_vector(vector))
                for chunk, vector in zip(chunks, vectors, strict=True)
            ]
        except (EmbeddingError, ValueError) as exc:
            raise DemoError(
                "The PDF could not be embedded.", "embedding_failed"
            ) from exc

    def _ensure_index(
        self, document: Document, model: str, progress: Progress
    ) -> tuple[list[IndexedChunk], bool]:
        key = _MODEL_KEYS[model]
        index = self._store.index(document, key)
        if index is not None:
            return index, True
        progress("extract")
        parsed = _local_pdf(self.pdf_path(document.id))
        index = self._build_index(document, parsed, model, progress)
        progress("index")
        self._store.save(document, key, index)
        return index, False

    def ask(
        self,
        question: str,
        document_ids: list[str],
        embedding: str,
        generation: str,
        progress: Progress,
    ) -> AskResult:
        query = normalize_for_search(question)
        if not query or len(question) > MAX_QUESTION_CHARS:
            raise DemoError(f"Enter a question of 1–{MAX_QUESTION_CHARS} characters.")
        provider = self._providers.get(generation)
        if provider is None:
            raise DemoError("Choose an available answer model.", "unknown_model")
        library = self._store.documents()
        wanted = set(document_ids)
        documents = [doc for doc in library if doc.id in wanted]
        if not documents or len(documents) != len(wanted):
            raise DemoError(
                "Choose an available PDF from the library.", "document_not_found"
            )

        encoder = self._encoder(embedding)
        try:
            vector = _unit_vector(encoder.embed_query(query))
        except (EmbeddingError, ValueError) as exc:
            raise DemoError(
                "The question could not be embedded.", "embedding_failed"
            ) from exc

        hits: list[SearchHit] = []
        with self._writes:
            for document in documents:
                index, _ = self._ensure_index(document, embedding, progress)
                hits.extend(
                    nlargest(
                        TOP_K,
                        (
                            SearchHit(row.chunk, sumprod(vector, row.vector))
                            for row in index
                        ),
                        key=lambda hit: hit.score,
                    )
                )
        progress("retrieve")
        hits = nlargest(TOP_K, hits, key=lambda hit: hit.score)
        if embedding == "lexical":
            hits = [hit for hit in hits if hit.score > 0]
        progress("generate")
        context_budget, output_budget = 8192, 512
        if isinstance(provider, DemoLanguageModel):
            context_budget = provider.context_budget
            output_budget = provider.max_output_tokens or output_budget
        try:
            result = answer_question(
                question,
                hits,
                provider,
                max_tokens=context_budget,
                reserved_output_tokens=output_budget,
            )
        except (AnswerError, ValueError) as exc:
            raise DemoError(
                "The answer model could not produce a valid cited response.",
                "generation_failed",
            ) from exc
        progress("done")
        preview: QueryPreview = {
            "dimensions": len(vector),
            "vector": _sample(vector),
            "hits": [
                {
                    "document_id": hit.chunk.document_id,
                    "document_name": hit.chunk.document_name,
                    "page_number": hit.chunk.page_number,
                    "chunk_id": hit.chunk.chunk_id,
                    "excerpt": hit.chunk.excerpt[:350],
                    "score": round(hit.score, 6),
                }
                for hit in hits
            ],
        }
        if isinstance(result, AnsweredAnswer):
            citations: list[CitationView] = [
                {
                    "document_id": citation.document_id,
                    "document_name": citation.document_name,
                    "page_number": citation.page_number,
                    "chunk_id": citation.chunk_id,
                    "excerpt": citation.excerpt,
                }
                for citation in result.citations
            ]
            return {
                "answer": result.answer,
                "insufficient_evidence": False,
                "citations": citations,
                "preview": preview,
            }
        return {
            "answer": "",
            "insufficient_evidence": True,
            "citations": [],
            "preview": preview,
        }
