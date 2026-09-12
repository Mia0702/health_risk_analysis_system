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
    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        return _RpcCall(self.data, self.error)


def _vector():
    return [0.01] * 1536


def test_embedding_dimension_is_enforced(monkeypatch):
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1536")
    adapter = PgVectorAdapter(client=_Client())
    result = adapter.search_chunks([0.1] * 10)
    assert result["status"] == "insufficient_input"
    assert "dimension mismatch" in result["error"].lower()


def test_approved_rpc_results_are_returned_as_found():
    row = {"chunk_id": "chunk-1", "content": "approved evidence", "similarity": 0.9}
    adapter = PgVectorAdapter(client=_Client([row]))
    result = adapter.search_chunks(_vector())
    assert result == {"status": "found", "matches": [row]}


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
