import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.index_rag_documents import index_document


class _ExistingDocumentAdapter:
    embedding_model = "text-embedding-3-small"

    def __init__(self):
        self.upsert_called = False

    def find_document_by_hash(self, **kwargs):
        return {"id": "existing-document"}

    def upsert_document_metadata(self, **kwargs):
        self.upsert_called = True
        raise AssertionError("unchanged content must not be upserted")


def test_same_content_hash_does_not_recompute_embedding(tmp_path):
    document = tmp_path / "evidence.txt"
    document.write_text("Stable approved evidence text.", encoding="utf-8")
    adapter = _ExistingDocumentAdapter()
    embed_calls = []

    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: embed_calls.append(texts),
        source_type="official",
        external_id="official:stable",
    )

    assert result["status"] == "unchanged"
    assert embed_calls == []
    assert adapter.upsert_called is False


class _FailingVersionAdapter:
    embedding_model = "text-embedding-3-small"

    def __init__(self):
        self.deactivated = []
        self.activated = []

    def find_document_by_hash(self, **kwargs):
        return None

    def upsert_document_metadata(self, **kwargs):
        assert kwargs["is_active"] is False
        return {"id": "new-inactive-document"}

    def upsert_chunks(self, document_id, chunks):
        raise RuntimeError("chunk write failed")

    def activate_document_version(self, document_id):
        self.activated.append(document_id)

    def delete_or_deactivate_document_chunks(self, document_id):
        self.deactivated.append(document_id)


def test_failed_document_version_never_becomes_active(tmp_path):
    document = tmp_path / "evidence.txt"
    document.write_text("New evidence text.", encoding="utf-8")
    adapter = _FailingVersionAdapter()

    try:
        index_document(
            document,
            adapter=adapter,
            embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
            source_type="literature",
            external_id="paper:1",
        )
    except RuntimeError as exc:
        assert "chunk write failed" in str(exc)
    else:
        raise AssertionError("expected indexing failure")

    assert adapter.activated == []
    assert adapter.deactivated == ["new-inactive-document"]


class _SuccessfulVersionAdapter:
    embedding_model = "text-embedding-3-small"

    def __init__(self):
        self.document_payload = None
        self.chunk_payloads = []
        self.activated = []

    def find_document_by_hash(self, **kwargs):
        return None

    def upsert_document_metadata(self, **kwargs):
        self.document_payload = kwargs
        return {"id": "approved-document"}

    def upsert_chunks(self, document_id, chunks):
        self.chunk_payloads.extend(chunks)

    def activate_document_version(self, document_id):
        self.activated.append(document_id)

    def delete_or_deactivate_document_chunks(self, document_id):
        raise AssertionError("successful indexing must not be deactivated")


def test_chunks_are_active_before_approved_document_activation(tmp_path):
    document = tmp_path / "approved-evidence.txt"
    document.write_text("Approved evidence text.", encoding="utf-8")
    adapter = _SuccessfulVersionAdapter()

    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
        source_type="official",
        external_id="official:approved",
        version="2",
        review_status="approved",
    )

    assert result["status"] == "indexed"
    assert adapter.document_payload["is_active"] is False
    assert adapter.document_payload["version"] == "2"
    assert adapter.chunk_payloads
    assert all(chunk["is_active"] is True for chunk in adapter.chunk_payloads)
    assert adapter.activated == ["approved-document"]
    assert result["is_active"] is True


def test_pending_document_is_indexed_without_activation(tmp_path):
    document = tmp_path / "pending-evidence.txt"
    document.write_text("Pending evidence text.", encoding="utf-8")
    adapter = _SuccessfulVersionAdapter()

    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
        source_type="literature",
        external_id="literature:pending",
        review_status="pending",
    )

    assert result["status"] == "indexed"
    assert result["review_status"] == "pending"
    assert result["is_active"] is False
    assert adapter.document_payload["is_active"] is False
    assert adapter.chunk_payloads
    assert all(chunk["is_active"] is True for chunk in adapter.chunk_payloads)
    assert adapter.activated == []
