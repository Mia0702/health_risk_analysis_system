import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.pgvector_adapter import PgVectorAdapter
from src.knowledge_retrieval_service import retrieve_rag_chunks


class _Result:
    def __init__(self, data):
        self.data = data


class _RpcCall:
    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error

    def execute(self):
        if self.error:
            raise self.error
        return _Result(self.data)


class _Client:
    def __init__(self, data=None, error=None, documents=None):
        self.data = data
        self.error = error
        self.documents = documents or []
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        return _RpcCall(self.data, self.error)

    def table(self, name):
        assert name == "rag_documents"
        return _DocumentQuery(self.documents)


class _DocumentQuery:
    def __init__(self, documents):
        self.documents = documents

    def select(self, fields):
        return self

    def in_(self, field, values):
        self.documents = [row for row in self.documents if row.get(field) in values]
        return self

    def execute(self):
        return _Result(self.documents)


class _TableClient:
    def __init__(self):
        self.payload = None
        self.conflict = None

    def table(self, name):
        assert name == "rag_documents"
        return self

    def upsert(self, payload, on_conflict):
        self.payload = payload
        self.conflict = on_conflict
        return self

    def execute(self):
        return _Result([{"id": "document-1"}])


def _vector():
    return [0.01] * 1536


def _document(**overrides):
    return {
        "id": "document-1",
        "external_id": "PUBMED-1",
        "title": "Evidence title",
        "source_type": "journal_summary",
        "source_uri": "https://example.test/evidence",
        "country_code": "US",
        "review_status": "approved",
        "visibility": "private",
        "embedding_model": "text-embedding-3-small",
        "is_active": True,
        "metadata": {"source_identifier": "PMID:1", "is_synthetic": False},
        **overrides,
    }


def test_embedding_dimension_is_enforced(monkeypatch):
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1536")
    adapter = PgVectorAdapter(client=_Client())
    result = adapter.search_chunks([0.1] * 10)
    assert result["status"] == "insufficient_input"
    assert "dimension mismatch" in result["error"].lower()


def test_document_payload_preserves_retrieved_at_and_metadata():
    client = _TableClient()
    adapter = PgVectorAdapter(client=client)
    result = adapter.upsert_document_metadata(
        external_id="PUBMED-1",
        source_type="journal_summary",
        source_uri="https://example.test/paper",
        country_code="us",
        retrieved_at="2026-09-11",
        content_hash="hash",
        metadata={"source_identifier": "PMID:1", "is_synthetic": False},
    )
    assert result["id"] == "document-1"
    assert client.payload["retrieved_at"] == "2026-09-11"
    assert client.payload["source_uri"] == "https://example.test/paper"
    assert client.payload["country_code"] == "US"
    assert client.payload["metadata"]["source_identifier"] == "PMID:1"
    assert client.payload["metadata"]["is_synthetic"] is False


def test_approved_rpc_results_are_returned_as_found():
    row = {"chunk_id": "chunk-1", "document_id": "document-1", "content": "approved evidence", "similarity": 0.9}
    adapter = PgVectorAdapter(client=_Client([row], documents=[_document()]))
    result = adapter.search_chunks(_vector())
    assert result["status"] == "found"
    assert result["matches"][0]["review_status"] == "approved"


def test_country_and_source_filters_are_sent_to_sql_rpc():
    client = _Client([])
    adapter = PgVectorAdapter(client=client)
    result = adapter.search_chunks(
        _vector(), source_types=["official"], country_codes=["tw"], match_count=500
    )
    assert result["status"] == "connected_no_match"
    name, params = client.calls[0]
    assert name == "match_rag_chunks"
    assert params["p_source_types"] == ["official"]
    assert params["p_country_codes"] == ["TW"]
    assert params["p_match_count"] == 50


def test_successful_empty_rpc_is_connected_no_match():
    adapter = PgVectorAdapter(client=_Client([]))
    assert adapter.search_chunks(_vector())["status"] == "connected_no_match"


def test_supabase_failure_is_unavailable():
    adapter = PgVectorAdapter(client=_Client(error=RuntimeError("network down")))
    result = adapter.search_chunks(_vector())
    assert result["status"] == "unavailable"
    assert result["matches"] == []
    assert result["error_type"] == "RuntimeError"
    assert "error" not in result


def test_missing_supabase_configuration_preserves_diagnostic(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    adapter = PgVectorAdapter()
    assert adapter.available is False
    assert isinstance(adapter.initialization_error, RuntimeError)
    message = str(adapter.initialization_error)
    assert "SUPABASE_URL" in message
    assert "SUPABASE_SERVICE_ROLE_KEY" in message


def test_missing_query_embedding_is_insufficient_input():
    adapter = PgVectorAdapter(client=_Client())
    assert adapter.search_chunks(None)["status"] == "insufficient_input"


def test_different_embedding_model_cannot_be_mixed():
    client = _Client([])
    adapter = PgVectorAdapter(client=client)
    result = adapter.search_chunks(_vector(), embedding_model="different-model")
    assert result["status"] == "insufficient_input"
    assert client.calls == []


def test_configured_model_is_always_sent_to_rpc():
    client = _Client([])
    adapter = PgVectorAdapter(client=client)
    adapter.search_chunks(_vector())
    assert client.calls[0][1]["p_embedding_model"] == "text-embedding-3-small"


def test_knowledge_service_delegates_rag_retrieval_to_adapter():
    class _Adapter:
        def search_chunks(self, query_embedding, **kwargs):
            return {"status": "found", "matches": [{"content": "evidence"}], "kwargs": kwargs}

    result = retrieve_rag_chunks(
        _vector(), source_types=["literature"], adapter=_Adapter()
    )
    assert result["status"] == "found"
    assert result["kwargs"]["source_types"] == ["literature"]


def test_synthetic_evidence_is_excluded_by_default_and_can_be_enabled():
    row = {"chunk_id": "chunk-1", "document_id": "document-1", "content": "synthetic", "similarity": 0.99}
    document = _document(
        source_type="synthetic_product_label",
        metadata={"source_identifier": "SYNTHETIC_TEST_DATA", "is_synthetic": True},
    )
    adapter = PgVectorAdapter(client=_Client([row], documents=[document]))
    assert adapter.search_chunks(_vector())["status"] == "connected_no_match"
    assert adapter.search_chunks(_vector(), allow_synthetic=True)["status"] == "found"
