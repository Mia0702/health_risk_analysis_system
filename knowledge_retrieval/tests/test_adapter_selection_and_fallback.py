import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.adapters.factory import create_knowledge_adapter
from src.adapters.local_csv_adapter import LocalCsvAdapter
from src.adapters.neo4j_adapter import KnowledgeAdapterUnavailable, Neo4jAdapter
import src.knowledge_retrieval_service as service
from src.knowledge_retrieval_service import retrieve_health_interactions
from src.matching_utils import normalize_term


def test_local_csv_adapter_can_query_fish_oil():
    adapter = LocalCsvAdapter()
    results = adapter.find_interactions(subjects=["fish oil"], max_results=5)

    assert len(results) >= 1
    assert results[0]["source"] == "local_health_interaction_csv"


def test_neo4j_adapter_missing_password_has_clear_error():
    with pytest.raises(KnowledgeAdapterUnavailable, match="NEO4J_PASSWORD is not set"):
        Neo4jAdapter(password="")


def test_neo4j_unavailable_falls_back_to_local_csv(monkeypatch):
    def fake_create(adapter_name):
        if adapter_name == "neo4j":
            raise KnowledgeAdapterUnavailable("simulated outage")
        return LocalCsvAdapter()

    monkeypatch.setattr(service, "create_knowledge_adapter", fake_create)

    result = retrieve_health_interactions(
        extracted_information={
            "entities": {"ingredients": ["fish oil"]},
            "label_information": {},
        },
        adapter_name="neo4j",
        save_outputs=False,
    )

    assert result["status"] == "success"
    assert result["fallback"]["used"] is True
    assert result["fallback"]["from"] == "neo4j"
    assert result["source"]["adapter"] == "local_csv_fallback"


def test_adapter_factory_creates_local_csv():
    assert isinstance(create_knowledge_adapter("local_csv"), LocalCsvAdapter)


def test_adapter_factory_rejects_unknown_adapter():
    with pytest.raises(ValueError, match="Unsupported knowledge adapter"):
        create_knowledge_adapter("unknown")


def test_matching_utils_normalize_term():
    assert normalize_term("非類固醇抗發炎藥物（NSAIDs）") == "非類固醇抗發炎藥物(nsaids)"
    assert normalize_term("  Omega   3  ") == "omega 3"
