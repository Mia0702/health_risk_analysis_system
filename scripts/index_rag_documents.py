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
_DEFAULT_SOURCE_URI = object()
MANIFEST_REQUIRED_FIELDS = {
    "file_name",
    "document_id",
    "source_type",
    "country_code",
    "source_url",
    "source_identifier",
    "is_synthetic",
}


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


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid manifest {path}: {exc}") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("documents"), list):
        raise ValueError("Manifest must contain a documents array")
    return manifest


def match_manifest_documents(
    paths: list[Path], manifest: dict[str, Any]
) -> list[tuple[Path, dict[str, Any]]]:
    input_names = [path.name for path in paths]
    duplicate_inputs = sorted({name for name in input_names if input_names.count(name) > 1})
    if duplicate_inputs:
        raise ValueError(f"Duplicate input file_name: {', '.join(duplicate_inputs)}")

    records: dict[str, dict[str, Any]] = {}
    duplicate_records: set[str] = set()
    for index, record in enumerate(manifest["documents"]):
        if not isinstance(record, dict):
            raise ValueError(f"Manifest document at index {index} must be an object")
        missing_fields = sorted(MANIFEST_REQUIRED_FIELDS - record.keys())
        if missing_fields:
            raise ValueError(
                f"Manifest document at index {index} is missing: {', '.join(missing_fields)}"
            )
        name = record["file_name"]
        if not isinstance(name, str) or not name or Path(name).name != name:
            raise ValueError(f"Invalid manifest file_name at index {index}")
        for field in ("document_id", "source_type", "country_code", "source_identifier"):
            if not isinstance(record[field], str) or not record[field].strip():
                raise ValueError(f"Invalid manifest {field} for {name}")
        if record["source_url"] is not None and not isinstance(record["source_url"], str):
            raise ValueError(f"Invalid manifest source_url for {name}")
        if not isinstance(record["is_synthetic"], bool):
            raise ValueError(f"Invalid manifest is_synthetic for {name}")
        if name in records:
            duplicate_records.add(name)
        records[name] = record
    if duplicate_records:
        raise ValueError(
            f"Duplicate manifest file_name: {', '.join(sorted(duplicate_records))}"
        )

    missing = sorted(set(input_names) - records.keys())
    extra = sorted(records.keys() - set(input_names))
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing manifest records: {', '.join(missing)}")
        if extra:
            details.append(f"extra manifest records: {', '.join(extra)}")
        raise ValueError("Manifest/input mismatch; " + "; ".join(details))
    return [(path, records[path.name]) for path in paths]


def manifest_metadata(manifest: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    return {
        "file_name": record["file_name"],
        "source_identifier": record["source_identifier"],
        "is_synthetic": record["is_synthetic"],
        "dataset_id": manifest.get("dataset_id"),
        "manifest_title": manifest.get("title"),
    }


def index_document(
    path: Path,
    *,
    adapter: PgVectorAdapter,
    embed_batch: Callable[[list[str]], list[list[float]]],
    source_type: str,
    external_id: str,
    version: str = "1",
    country_code: str | None = None,
    source_uri: str | None | object = _DEFAULT_SOURCE_URI,
    retrieved_at: str | None = None,
    metadata: dict[str, Any] | None = None,
    review_status: str = "pending",
    visibility: str = "private",
    activate: bool = False,
    batch_size: int = 32,
    chunk_size: int = 1800,
    overlap: int = 200,
) -> dict[str, Any]:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if activate and review_status != "approved":
        raise ValueError("Only approved documents may be activated")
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
        source_uri=str(path.resolve()) if source_uri is _DEFAULT_SOURCE_URI else source_uri,
        title=path.stem,
        country_code=country_code,
        retrieved_at=retrieved_at,
        review_status=review_status,
        visibility=visibility,
        content_hash=content_hash,
        metadata=metadata or {"file_name": path.name},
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
        if activate:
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
        "is_active": activate,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Index evidence documents into Supabase PGVector")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--source-type")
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
    parser.add_argument("--activate", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not args.manifest and not args.source_type:
        raise SystemExit("--source-type is required when --manifest is not used")
    if args.external_id and len(args.paths) != 1:
        raise SystemExit("--external-id may only be used with one path")
    if args.manifest and args.external_id:
        raise SystemExit("--external-id cannot be combined with --manifest")
    if args.activate and args.review_status != "approved":
        raise SystemExit("--activate requires --review-status approved")

    try:
        manifest = load_manifest(args.manifest) if args.manifest else None
        if manifest:
            matched = match_manifest_documents(args.paths, manifest)
        else:
            matched = [(path, None) for path in args.paths]
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    if args.dry_run:
        results = []
        for path, record in matched:
            units = extract_text_units(path)
            chunks = chunk_text_units(units, chunk_size=args.chunk_size, overlap=args.overlap)
            mapping = (
                {
                    "external_id": record["document_id"],
                    "file_name": record["file_name"],
                    "source_type": record["source_type"],
                    "country_code": record["country_code"],
                    "source_uri": record["source_url"],
                    "retrieved_at": manifest.get("created_at"),
                    "version": args.version,
                    "review_status": args.review_status,
                    "visibility": args.visibility,
                    "metadata": manifest_metadata(manifest, record),
                }
                if record
                else None
            )
            results.append(
                {"path": str(path), "chunk_count": len(chunks), "mapping": mapping}
            )
        print(json.dumps({"dry_run": True, "documents": results}, ensure_ascii=False, indent=2))
        return 0

    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    adapter = PgVectorAdapter()
    if not adapter.available:
        raise SystemExit("Supabase is unavailable; no documents were indexed")
    embedder = OpenAIEmbedder(
        model=adapter.embedding_model,
        dimensions=adapter.embedding_dimensions,
        retries=args.retries,
    )
    results = []
    for path, record in matched:
        external_id = record["document_id"] if record else (args.external_id or str(path.resolve()))
        try:
            result = index_document(
                path,
                adapter=adapter,
                embed_batch=embedder.embed_batch,
                source_type=record["source_type"] if record else args.source_type,
                external_id=external_id,
                version=args.version,
                country_code=record["country_code"] if record else args.country_code,
                source_uri=record["source_url"] if record else str(path.resolve()),
                retrieved_at=manifest.get("created_at") if manifest else None,
                metadata=manifest_metadata(manifest, record) if record else None,
                review_status=args.review_status,
                visibility=args.visibility,
                activate=args.activate,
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
