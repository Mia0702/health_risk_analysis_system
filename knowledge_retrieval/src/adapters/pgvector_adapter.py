from __future__ import annotations

import os
from typing import Any, Iterable

from supabase import Client, create_client


DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_EMBEDDING_DIMENSIONS = 1536
DEFAULT_MATCH_THRESHOLD = 0.75
DEFAULT_MATCH_COUNT = 8
VALID_REVIEW_STATUSES = {"pending", "approved", "rejected"}


def _int_setting(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float_setting(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


class PgVectorAdapter:
    """Persistence and similarity-search boundary for Supabase PGVector.

    This adapter stores and retrieves evidence only. It never generates an answer,
    and it keeps connection failures distinct from an empty successful result.
    """

    def __init__(self, client: Client | None = None) -> None:
        self.embedding_model = os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        self.embedding_dimensions = _int_setting(
            "EMBEDDING_DIMENSIONS", DEFAULT_EMBEDDING_DIMENSIONS
        )
        self.match_threshold = _float_setting("RAG_MATCH_THRESHOLD", DEFAULT_MATCH_THRESHOLD)
        self.match_count = _int_setting("RAG_MATCH_COUNT", DEFAULT_MATCH_COUNT)
        self.client: Client | None = client
        self.available = client is not None
        self.initialization_error: Exception | None = None

        if client is None:
            url = os.getenv("SUPABASE_URL")
            key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
            if url and key:
                try:
                    self.client = create_client(url, key)
                    self.available = True
                except Exception as exc:
                    self.client = None
                    self.available = False
                    self.initialization_error = exc
            else:
                missing = [
                    name
                    for name, value in (
                        ("SUPABASE_URL", url),
                        ("SUPABASE_SERVICE_ROLE_KEY", key),
                    )
                    if not value
                ]
                self.initialization_error = RuntimeError(
                    f"Missing required environment variables: {', '.join(missing)}"
                )

    def _require_available(self) -> Client:
        if not self.available or self.client is None:
            raise ConnectionError("Supabase PGVector is unavailable")
        return self.client

    def _validate_model(self, model: str | None, dimensions: int | None = None) -> str:
        selected = model or self.embedding_model
        selected_dimensions = dimensions or self.embedding_dimensions
        if selected != self.embedding_model:
            raise ValueError(
                f"Embedding model mismatch: expected {self.embedding_model}, got {selected}"
            )
        if selected_dimensions != self.embedding_dimensions or selected_dimensions != 1536:
            raise ValueError(
                f"Embedding dimension mismatch: expected 1536, got {selected_dimensions}"
            )
        return selected

    def _validate_embedding(self, embedding: Iterable[float]) -> list[float]:
        vector = list(embedding)
        if len(vector) != self.embedding_dimensions:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.embedding_dimensions}, got {len(vector)}"
            )
        return vector

    def upsert_document_metadata(
        self,
        *,
        external_id: str,
        source_type: str,
        content_hash: str,
        version: str = "1",
        review_status: str = "pending",
        source_uri: str | None = None,
        title: str | None = None,
        country_code: str | None = None,
        retrieved_at: str | None = None,
        visibility: str = "private",
        metadata: dict[str, Any] | None = None,
        embedding_model: str | None = None,
        embedding_dimensions: int | None = None,
        is_active: bool = False,
    ) -> dict[str, Any]:
        if (
            not external_id.strip()
            or not source_type.strip()
            or not content_hash.strip()
            or not version.strip()
        ):
            raise ValueError("external_id, source_type, content_hash, and version are required")
        if review_status not in VALID_REVIEW_STATUSES:
            raise ValueError(f"Invalid review_status: {review_status}")
        if visibility not in {"private", "public"}:
            raise ValueError(f"Invalid visibility: {visibility}")
        model = self._validate_model(embedding_model, embedding_dimensions)
        payload = {
            "external_id": external_id.strip(),
            "version": version.strip(),
            "source_type": source_type.strip(),
            "source_uri": source_uri,
            "title": title,
            "country_code": country_code.upper() if country_code else None,
            **({"retrieved_at": retrieved_at} if retrieved_at else {}),
            "review_status": review_status,
            "visibility": visibility,
            "embedding_model": model,
            "embedding_dimensions": self.embedding_dimensions,
            "content_hash": content_hash,
            "metadata": metadata or {},
            "is_active": is_active,
        }
        response = (
            self._require_available()
            .table("rag_documents")
            .upsert(
                payload,
                on_conflict="source_type,external_id,content_hash,embedding_model",
            )
            .execute()
        )
        rows = response.data or []
        if not rows:
            raise RuntimeError("Supabase did not return the upserted RAG document")
        return rows[0]

    def upsert_chunks(self, document_id: str, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not document_id or not chunks:
            raise ValueError("document_id and at least one chunk are required")
        payloads: list[dict[str, Any]] = []
        for chunk in chunks:
            model = self._validate_model(chunk.get("embedding_model"))
            embedding = self._validate_embedding(chunk["embedding"])
            payloads.append(
                {
                    "document_id": document_id,
                    "chunk_index": int(chunk["chunk_index"]),
                    "content": chunk["content"],
                    "content_hash": chunk["content_hash"],
                    "page_number": chunk.get("page_number"),
                    "section": chunk.get("section"),
                    "metadata": chunk.get("metadata") or {},
                    "embedding_model": model,
                    "embedding": embedding,
                    "is_active": bool(chunk.get("is_active", False)),
                }
            )
        response = (
            self._require_available()
            .table("rag_chunks")
            .upsert(payloads, on_conflict="document_id,chunk_index")
            .execute()
        )
        return response.data or []

    def search_chunks(
        self,
        query_embedding: Iterable[float] | None,
        *,
        source_types: list[str] | None = None,
        country_codes: list[str] | None = None,
        match_threshold: float | None = None,
        match_count: int | None = None,
        embedding_model: str | None = None,
        allow_synthetic: bool = False,
    ) -> dict[str, Any]:
        if query_embedding is None:
            return {"status": "insufficient_input", "matches": []}
        try:
            model = self._validate_model(embedding_model)
            vector = self._validate_embedding(query_embedding)
        except (TypeError, ValueError) as exc:
            return {"status": "insufficient_input", "matches": [], "error": str(exc)}
        if not self.available or self.client is None:
            error = self.initialization_error
            return {
                "status": "unavailable",
                "matches": [],
                "error_type": type(error).__name__ if error else "ConnectionError",
            }

        count = max(1, min(match_count or self.match_count, 50))
        threshold = match_threshold if match_threshold is not None else self.match_threshold
        params = {
            "p_query_embedding": vector,
            "p_match_threshold": max(0.0, min(float(threshold), 1.0)),
            "p_match_count": count,
            "p_source_types": source_types or None,
            "p_country_codes": [code.upper() for code in country_codes] if country_codes else None,
            "p_embedding_model": model,
        }
        try:
            response = self.client.rpc("match_rag_chunks", params).execute()
            rows = response.data or []
            if rows:
                document_ids = list(
                    dict.fromkeys(row.get("document_id") for row in rows if row.get("document_id"))
                )
                documents_response = (
                    self.client.table("rag_documents")
                    .select(
                        "id,external_id,title,source_type,source_uri,country_code,"
                        "review_status,visibility,embedding_model,is_active,metadata"
                    )
                    .in_("id", document_ids)
                    .execute()
                )
                documents = {
                    str(document["id"]): document
                    for document in (documents_response.data or [])
                }
                enriched_rows = []
                for row in rows:
                    document = documents.get(str(row.get("document_id")))
                    if not document:
                        continue
                    metadata = document.get("metadata") or {}
                    is_synthetic = bool(metadata.get("is_synthetic", False))
                    if (
                        document.get("review_status") != "approved"
                        or not document.get("is_active")
                        or document.get("embedding_model") != model
                        or (not allow_synthetic and is_synthetic)
                        or (
                            not allow_synthetic
                            and document.get("source_type") == "synthetic_product_label"
                        )
                    ):
                        continue
                    enriched_rows.append(
                        {
                            **row,
                            "external_id": document.get("external_id"),
                            "title": document.get("title"),
                            "source_type": document.get("source_type"),
                            "source_uri": document.get("source_uri"),
                            "country_code": document.get("country_code"),
                            "review_status": document.get("review_status"),
                            "visibility": document.get("visibility"),
                            "is_synthetic": is_synthetic,
                            "document_metadata": metadata,
                        }
                    )
                rows = enriched_rows[:count]
        except Exception as exc:
            return {
                "status": "unavailable",
                "matches": [],
                "error_type": type(exc).__name__,
            }
        if not rows:
            return {"status": "connected_no_match", "matches": []}
        return {"status": "found", "matches": rows}

    def delete_or_deactivate_document_chunks(self, document_id: str, *, delete: bool = False) -> None:
        client = self._require_available()
        if delete:
            client.table("rag_documents").delete().eq("id", document_id).execute()
            return
        client.table("rag_chunks").update({"is_active": False}).eq(
            "document_id", document_id
        ).execute()
        client.table("rag_documents").update({"is_active": False}).eq(
            "id", document_id
        ).execute()

    def find_document_by_hash(
        self, *, source_type: str, external_id: str, content_hash: str
    ) -> dict[str, Any] | None:
        response = (
            self._require_available()
            .table("rag_documents")
            .select("*")
            .eq("source_type", source_type)
            .eq("external_id", external_id)
            .eq("content_hash", content_hash)
            .eq("embedding_model", self.embedding_model)
            .limit(1)
            .execute()
        )
        rows = response.data or []
        return rows[0] if rows else None

    def activate_document_version(self, document_id: str) -> None:
        self._require_available().rpc(
            "activate_rag_document_version", {"p_document_id": document_id}
        ).execute()
