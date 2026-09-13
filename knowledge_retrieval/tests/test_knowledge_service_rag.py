import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.knowledge_retrieval_service import retrieve_health_interactions


class _RagAdapter:
    available = True
    embedding_model = "text-embedding-3-small"
    embedding_dimensions = 1536

    def __init__(self, result):
        self.result = result

    def search_chunks(self, query_embedding, **kwargs):
        return self.result


def _semantic(question="test question"):
    return {"entities": {}, "label_information": {}, "raw_text": question}


def _embed(question, model, dimensions):
    return [0.01] * dimensions


def _match():
    return {
        "document_id": "document-1",
        "title": "Reviewed paper",
        "content": "Reviewed evidence text",
        "similarity": 0.91,
        "source_type": "journal_summary",
        "source_uri": "https://example.test/paper",
        "external_id": "PUBMED-1",
        "country_code": "US",
        "review_status": "approved",
        "visibility": "private",
        "is_synthetic": False,
        "document_metadata": {"source_identifier": "PMID:1"},
    }


def test_formal_service_returns_complete_rag_evidence():
    result = retrieve_health_interactions(
        _semantic(), save_outputs=False,
        rag_adapter=_RagAdapter({"status": "found", "matches": [_match()]}),
        rag_embed_query=_embed,
    )
    rag = result["rag_evidence"]
    assert rag["status"] == "available"
    evidence = rag["evidence"][0]
    assert set(evidence) == {
        "document_id", "document_title", "chunk_text", "similarity",
        "source_type", "source_url", "source_identifier", "country_code",
        "review_status", "visibility", "is_synthetic",
    }
    assert evidence["source_identifier"] == "PMID:1"


def test_formal_service_reports_no_evidence():
    result = retrieve_health_interactions(
        _semantic(), save_outputs=False,
        rag_adapter=_RagAdapter({"status": "connected_no_match", "matches": []}),
        rag_embed_query=_embed,
    )
    assert result["rag_evidence"] == {"status": "no_evidence", "evidence": []}


def test_pgvector_failure_does_not_break_existing_retrieval():
    result = retrieve_health_interactions(
        _semantic(), save_outputs=False,
        rag_adapter=_RagAdapter({"status": "unavailable", "matches": [], "error_type": "APIError"}),
        rag_embed_query=_embed,
    )
    assert result["status"] == "success"
    assert "interaction_results" in result
    assert result["rag_evidence"] == {
        "status": "unavailable", "evidence": [], "error_type": "APIError"
    }


def test_rag_can_be_disabled_for_backward_compatible_callers():
    result = retrieve_health_interactions(_semantic(), save_outputs=False, include_rag=False)
    assert "rag_evidence" not in result
