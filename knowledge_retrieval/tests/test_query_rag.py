import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

import query_rag as query_module
from query_rag import INSUFFICIENT_DATA_MESSAGE, RAGQueryUnavailable, query_rag

import pytest


class _Adapter:
    embedding_model = "text-embedding-3-small"
    embedding_dimensions = 1536

    def __init__(self, result):
        self.result = result

    def search_chunks(self, query_embedding, **kwargs):
        assert len(query_embedding) == self.embedding_dimensions
        assert kwargs["match_count"] == 5
        return self.result


def _embed_query(question, model, dimensions):
    assert question
    assert model == "text-embedding-3-small"
    assert dimensions == 1536
    return [0.01] * dimensions


def test_query_with_results_displays_source_fields():
    adapter = _Adapter(
        {
            "status": "found",
            "matches": [
                {
                    "document_id": "doc-1",
                    "title": "Approved evidence",
                    "external_id": "SRC-1",
                    "source_type": "journal_summary",
                    "source_uri": "https://example.test/source",
                    "similarity": 0.91,
                    "content": "evidence text",
                }
            ],
        }
    )
    output = query_rag(
        "test question",
        adapter=adapter,
        embed_query=_embed_query,
        threshold=0.75,
        top_k=5,
    )
    assert "document_id: doc-1" in output
    assert "document_title: Approved evidence" in output
    assert "source_url: https://example.test/source" in output
    assert "source_identifier: SRC-1" in output


def test_query_without_results_displays_insufficient_data():
    output = query_rag(
        "test question",
        adapter=_Adapter({"status": "connected_no_match", "matches": []}),
        embed_query=_embed_query,
        threshold=0.75,
        top_k=5,
    )
    assert output == INSUFFICIENT_DATA_MESSAGE


def test_low_similarity_result_is_not_treated_as_evidence():
    output = query_rag(
        "test question",
        adapter=_Adapter(
            {"status": "found", "matches": [{"similarity": 0.74, "content": "weak"}]}
        ),
        embed_query=_embed_query,
        threshold=0.75,
        top_k=5,
    )
    assert output == INSUFFICIENT_DATA_MESSAGE


def test_rpc_unavailable_is_not_treated_as_empty_success():
    adapter = _Adapter(
        {"status": "unavailable", "matches": [], "error_type": "APIError", "error": "RPC failed"}
    )
    with pytest.raises(RAGQueryUnavailable, match="APIError: RPC failed"):
        query_rag(
            "test question",
            adapter=adapter,
            embed_query=_embed_query,
            threshold=0.75,
            top_k=5,
        )


def test_main_loads_root_env_and_returns_nonzero_with_masked_error(
    monkeypatch, capsys
):
    secret = "eyJabcdefghijk.abcdefghijkl.abcdefghijkl"
    loaded = []

    class _UnavailableAdapter:
        available = False
        match_threshold = 0.75
        initialization_error = RuntimeError(f"client rejected {secret}")

    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", secret)
    monkeypatch.setattr("dotenv.load_dotenv", lambda path, override: loaded.append((path, override)))
    monkeypatch.setattr(query_module, "PgVectorAdapter", _UnavailableAdapter)
    monkeypatch.setattr(sys, "argv", ["query_rag.py", "question"])

    assert query_module.main() == 1
    error = capsys.readouterr().err
    assert secret not in error
    assert "[REDACTED:SUPABASE_SERVICE_ROLE_KEY]" in error
    assert loaded == [(query_module.PROJECT_ROOT / ".env", False)]
