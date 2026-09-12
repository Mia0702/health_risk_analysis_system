from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_RETRIEVAL_ROOT = PROJECT_ROOT / "knowledge_retrieval"
if str(KNOWLEDGE_RETRIEVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(KNOWLEDGE_RETRIEVAL_ROOT))

from src.adapters.pgvector_adapter import (  # noqa: E402
    DEFAULT_EMBEDDING_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL,
    PgVectorAdapter,
)


SUPPORTED_SUFFIXES = {".pdf", ".txt", ".text", ".html", ".htm"}


@dataclass(frozen=True)
class TextUnit:
    text: str
    page_number: int | None = None
    section: str | None = None


def _clean_text(value: str) -> str:
    return "\n".join(line.strip() for line in value.splitlines() if line.strip())


def extract_text_units(path: Path) -> list[TextUnit]:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported document type: {suffix}")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return [
            TextUnit(text=cleaned, page_number=index)
            for index, page in enumerate(reader.pages, start=1)
            if (cleaned := _clean_text(page.extract_text() or ""))
        ]
    raw = path.read_text(encoding="utf-8")
    if suffix in {".html", ".htm"}:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(raw, "html.parser")
        for node in soup(["script", "style", "noscript"]):
            node.decompose()
        title = _clean_text(soup.title.get_text(" ", strip=True)) if soup.title else None
        return [TextUnit(text=_clean_text(soup.get_text("\n")), section=title)]
    return [TextUnit(text=_clean_text(raw))]


def chunk_text_units(
    units: Iterable[TextUnit], *, chunk_size: int = 1800, overlap: int = 200
) -> list[dict[str, Any]]:
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and overlap must be smaller")
    chunks: list[dict[str, Any]] = []
    for unit in units:
        start = 0
        while start < len(unit.text):
            end = min(start + chunk_size, len(unit.text))
            if end < len(unit.text):
                boundary = unit.text.rfind(" ", start + chunk_size // 2, end)
                if boundary > start:
                    end = boundary
            content = unit.text[start:end].strip()
            if content:
                chunks.append(
                    {
                        "chunk_index": len(chunks),
                        "content": content,
                        "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                        "page_number": unit.page_number,
                        "section": unit.section,
                        "metadata": {},
                    }
                )
            if end >= len(unit.text):
                break
            start = max(end - overlap, start + 1)
    return chunks


class OpenAIEmbedder:
    def __init__(
        self,
        *,
        model: str = DEFAULT_EMBEDDING_MODEL,
        dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
        retries: int = 3,
    ) -> None:
        from openai import OpenAI

        self.client = OpenAI()
        self.model = model
        self.dimensions = dimensions
        self.retries = max(1, retries)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        last_error: Exception | None = None
        for attempt in range(self.retries):
            try:
                response = self.client.embeddings.create(
                    model=self.model,
                    dimensions=self.dimensions,
                    input=texts,
                )
                vectors = [item.embedding for item in response.data]
                if len(vectors) != len(texts) or any(
                    len(vector) != self.dimensions for vector in vectors
                ):
                    raise ValueError("Embedding response count or dimensions are invalid")
                return vectors
            except Exception as exc:
                last_error = exc
                if attempt + 1 < self.retries:
                    time.sleep(2**attempt)
        raise RuntimeError("Embedding request failed after retries") from last_error


def _batched(items: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def index_document(
    path: Path,
    *,
    adapter: PgVectorAdapter,
    embed_batch: Callable[[list[str]], list[list[float]]],
    source_type: str,
    external_id: str,
    version: str = "1",
    country_code: str | None = None,
    review_status: str = "pending",
    visibility: str = "private",
    batch_size: int = 32,
    chunk_size: int = 1800,
    overlap: int = 200,
) -> dict[str, Any]:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    units = extract_text_units(path)
    chunks = chunk_text_units(units, chunk_size=chunk_size, overlap=overlap)
    if not chunks:
        raise ValueError(f"No clean text extracted from {path}")
    canonical_text = "\n\n".join(unit.text for unit in units)
    content_hash = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
    existing = adapter.find_document_by_hash(
        source_type=source_type, external_id=external_id, content_hash=content_hash
    )
    if existing:
        return {
            "status": "unchanged",
            "document_id": existing.get("id"),
            "content_hash": content_hash,
            "chunk_count": len(chunks),
        }

    document = adapter.upsert_document_metadata(
        external_id=external_id,
        version=version,
        source_type=source_type,
        source_uri=str(path.resolve()),
        title=path.stem,
        country_code=country_code,
        review_status=review_status,
        visibility=visibility,
        content_hash=content_hash,
        metadata={"file_name": path.name},
        is_active=False,
    )
    document_id = document["id"]
    try:
        for batch in _batched(chunks, batch_size):
            embeddings = embed_batch([chunk["content"] for chunk in batch])
            if len(embeddings) != len(batch):
                raise ValueError("Embedding response count does not match chunk count")
            payloads = []
            for chunk, embedding in zip(batch, embeddings):
                payloads.append(
                    {
                        **chunk,
                        "embedding": embedding,
                        "embedding_model": adapter.embedding_model,
                        # Chunks become eligible before the document is published.
                        # Retrieval still excludes them while the document is inactive.
                        "is_active": True,
                    }
                )
            adapter.upsert_chunks(document_id, payloads)
        if review_status == "approved":
            adapter.activate_document_version(document_id)
    except Exception:
        adapter.delete_or_deactivate_document_chunks(document_id)
        raise
    return {
        "status": "indexed",
        "document_id": document_id,
        "content_hash": content_hash,
        "chunk_count": len(chunks),
        "review_status": review_status,
        "is_active": review_status == "approved",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Index evidence documents into Supabase PGVector")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--source-type", required=True)
    parser.add_argument("--external-id")
    parser.add_argument("--version", default="1")
    parser.add_argument("--country-code")
    parser.add_argument("--review-status", choices=("pending", "approved", "rejected"), default="pending")
    parser.add_argument("--visibility", choices=("private", "public"), default="private")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--chunk-size", type=int, default=1800)
    parser.add_argument("--overlap", type=int, default=200)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.external_id and len(args.paths) != 1:
        raise SystemExit("--external-id may only be used with one path")
    if args.dry_run:
        results = []
        for path in args.paths:
            units = extract_text_units(path)
            chunks = chunk_text_units(units, chunk_size=args.chunk_size, overlap=args.overlap)
            results.append({"path": str(path), "chunk_count": len(chunks)})
        print(json.dumps({"dry_run": True, "documents": results}, ensure_ascii=False, indent=2))
        return 0

    adapter = PgVectorAdapter()
    if not adapter.available:
        raise SystemExit("Supabase is unavailable; no documents were indexed")
    embedder = OpenAIEmbedder(
        model=adapter.embedding_model,
        dimensions=adapter.embedding_dimensions,
        retries=args.retries,
    )
    results = []
    for path in args.paths:
        external_id = args.external_id or str(path.resolve())
        try:
            result = index_document(
                path,
                adapter=adapter,
                embed_batch=embedder.embed_batch,
                source_type=args.source_type,
                external_id=external_id,
                version=args.version,
                country_code=args.country_code,
                review_status=args.review_status,
                visibility=args.visibility,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
                overlap=args.overlap,
            )
        except Exception as exc:
            result = {"status": "failed", "path": str(path), "error": str(exc)}
        results.append(result)
    print(json.dumps({"documents": results}, ensure_ascii=False, indent=2))
    return 1 if any(item["status"] == "failed" for item in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
