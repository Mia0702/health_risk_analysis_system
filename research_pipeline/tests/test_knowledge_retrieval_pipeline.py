import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for module_name in list(sys.modules):
    if (
        module_name == "src"
        or module_name.startswith("src.")
        or module_name == "config"
        or module_name.startswith("config.")
    ):
        sys.modules.pop(module_name, None)

import src.research_pipeline_service as service
from src.knowledge_bridge import normalize_semantic_input_for_knowledge


def test_include_knowledge_retrieval_false_preserves_old_flow(monkeypatch):
    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        "text",
        (
            lambda text: {"content": {"text": text}},
            lambda result: result["content"]["text"],
            "text",
        ),
    )
    monkeypatch.setattr(
        service,
        "run_semantic_extraction",
        lambda text, source_tool, source_type: {"extracted_information": {"claims": []}},
    )
    monkeypatch.setattr(
        service,
        "run_claim_detection",
        lambda text: {"claim_keyword_status": "not_found", "matches": []},
    )

    result = service.run_research_pipeline(
        input_type="text",
        text="plain test input",
        include_knowledge_retrieval=False,
        save_outputs=False,
    )

    assert result["status"] == "success"
    assert result["pipeline"]["include_knowledge_retrieval"] is False
    assert result["knowledge_retrieval_stage"]["enabled"] is False
    assert result["knowledge_retrieval_stage"]["status"] == "disabled"
    assert result["knowledge_retrieval_stage"]["result"] is None
    assert result["claim_detection_stage"]["enabled"] is True


@pytest.mark.parametrize(
    ("input_type", "run_attr", "extract_attr", "input_kwargs"),
    [
        ("text", "run_text_tool", "extract_text_from_text_tool_result", {"text": "product alpha with drug beta"}),
        ("image", "run_image_tool", "extract_text_from_image_tool_result", {"image_path": "sample.png"}),
        ("speech", "run_speech_tool", "extract_text_from_speech_tool_result", {"audio_path": "sample.wav"}),
    ],
)
def test_knowledge_retrieval_is_called_for_text_image_and_speech(
    monkeypatch,
    input_type,
    run_attr,
    extract_attr,
    input_kwargs,
):
    def fake_run_tool(value):
        return {"content": {"text": value}}

    def fake_extract_text(result):
        return result["content"]["text"]

    def fake_semantic(text, source_tool, source_type):
        return {
            "extracted_information": {
                "entities": {"products": ["product_alpha"], "drugs": ["drug_beta"]},
                "label_information": {"ingredients": ["product_alpha"]},
                "claims": [],
            }
        }

    def fake_knowledge(semantic_input, adapter_name="local_csv", save_outputs=True):
        assert adapter_name == "local_csv"
        assert semantic_input["extracted_information"]["entities"]["products"] == ["product_alpha"]
        assert semantic_input["extracted_information"]["entities"]["drugs"] == ["drug_beta"]
        return {
            "knowledge_status": "partial",
            "interaction_results": [
                {"subject": "product_alpha", "object": "drug_beta", "severity": "medium"}
            ],
        }

    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        input_type,
        (fake_run_tool, fake_extract_text, service.BRIDGE_BY_INPUT_TYPE[input_type][2]),
    )
    monkeypatch.setattr(service, "run_semantic_extraction", fake_semantic)
    monkeypatch.setattr(service, "run_knowledge_retrieval", fake_knowledge)
    monkeypatch.setattr(
        service,
        "run_claim_detection",
        lambda text: {"claim_keyword_status": "not_found", "matches": []},
    )

    result = service.run_research_pipeline(
        input_type=input_type,
        include_knowledge_retrieval=True,
        save_outputs=False,
        **input_kwargs,
    )

    assert result["status"] == "success"
    assert result["pipeline"]["include_knowledge_retrieval"] is True
    assert result["knowledge_retrieval_stage"]["enabled"] is True
    assert result["knowledge_retrieval_stage"]["status"] == "partial"
    assert result["knowledge_retrieval_stage"]["result"]["knowledge_status"] == "partial"


def test_link_combined_result_normalize_semantic_input_for_knowledge():
    combined = {
        "combined_entities": {
            "products": ["product_alpha"],
            "ingredients": ["omega_3"],
            "drugs": ["drug_beta"],
            "foods": [],
            "supplements": [],
            "diseases_or_conditions": ["condition_gamma"],
        },
        "combined_label_information": [
            {
                "label_information": {
                    "ingredients": ["epa"],
                    "active_or_key_ingredients": ["product_alpha"],
                }
            }
        ],
        "combined_claims": [{"claim": {"claim_text": "supports circulation"}}],
    }

    normalized = normalize_semantic_input_for_knowledge(combined)
    assert normalized["entities"]["products"] == ["product_alpha"]
    assert normalized["entities"]["ingredients"] == ["omega_3"]
    assert normalized["entities"]["drugs"] == ["drug_beta"]
    assert normalized["label_information"]["ingredients"] == ["epa"]
    assert normalized["label_information"]["active_or_key_ingredients"] == ["product_alpha"]
    assert isinstance(normalized["claims"], list)


def test_knowledge_retrieval_failure_does_not_abort_pipeline(monkeypatch):
    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        "text",
        (
            lambda text: {"content": {"text": text}},
            lambda result: result["content"]["text"],
            "text",
        ),
    )
    monkeypatch.setattr(
        service,
        "run_semantic_extraction",
        lambda text, source_tool, source_type: {"extracted_information": {"claims": []}},
    )
    monkeypatch.setattr(
        service,
        "run_claim_detection",
        lambda text: {"claim_keyword_status": "not_found", "matches": []},
    )

    def fail_knowledge(semantic_input, adapter_name="local_csv", save_outputs=True):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(service, "run_knowledge_retrieval", fail_knowledge)

    result = service.run_research_pipeline(
        input_type="text",
        text="product alpha with drug beta",
        include_knowledge_retrieval=True,
        save_outputs=False,
    )

    assert result["status"] == "success"
    assert result["knowledge_retrieval_stage"]["enabled"] is True
    assert result["knowledge_retrieval_stage"]["status"] == "failed"
    assert result["knowledge_retrieval_stage"]["error"]["type"] == "knowledge_retrieval_error"


def test_pipeline_adds_claim_detection_stage(monkeypatch):
    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        "text",
        (
            lambda text: {"content": {"text": text}},
            lambda result: result["content"]["text"],
            "text",
        ),
    )
    monkeypatch.setattr(
        service,
        "run_semantic_extraction",
        lambda text, source_tool, source_type: {"extracted_information": {"claims": []}},
    )
    monkeypatch.setattr(
        service,
        "run_claim_detection",
        lambda text: {
            "claim_keyword_status": "found",
            "matches": [{"keyword": "根治", "risk_level": "high", "risk_weight": 40}],
        },
    )

    result = service.run_research_pipeline(
        input_type="text",
        text="這款產品可以根治糖尿病",
        include_claim_detection=True,
        save_outputs=False,
    )

    assert result["status"] == "success"
    assert result["claim_detection_stage"]["enabled"] is True
    assert result["claim_detection_stage"]["status"] == "found"
    assert result["claim_detection_stage"]["result"]["matches"]

def test_knowledge_adapter_defaults_to_local_csv(monkeypatch):
    captured = {}

    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        "text",
        (
            lambda text: {"content": {"text": text}},
            lambda result: result["content"]["text"],
            "text",
        ),
    )
    monkeypatch.setattr(
        service,
        "run_semantic_extraction",
        lambda text, source_tool, source_type: {"extracted_information": {"claims": []}},
    )
    monkeypatch.setattr(
        service,
        "run_claim_detection",
        lambda text: {"claim_keyword_status": "not_found", "matches": []},
    )

    def fake_knowledge(semantic_input, adapter_name="local_csv", save_outputs=True):
        captured["adapter_name"] = adapter_name
        return {"knowledge_status": "not_found", "interaction_results": []}

    monkeypatch.setattr(service, "run_knowledge_retrieval", fake_knowledge)

    result = service.run_research_pipeline(
        input_type="text",
        text="plain test input",
        include_knowledge_retrieval=True,
        save_outputs=False,
    )

    assert result["status"] == "success"
    assert captured["adapter_name"] == "local_csv"


def test_knowledge_adapter_neo4j_is_passed_to_bridge(monkeypatch):
    captured = {}

    monkeypatch.setitem(
        service.BRIDGE_BY_INPUT_TYPE,
        "text",
        (
            lambda text: {"content": {"text": text}},
            lambda result: result["content"]["text"],
            "text",
        ),
    )
    monkeypatch.setattr(
        service,
        "run_semantic_extraction",
        lambda text, source_tool, source_type: {"extracted_information": {"claims": []}},
    )
    monkeypatch.setattr(
        service,
        "run_claim_detection",
        lambda text: {"claim_keyword_status": "not_found", "matches": []},
    )

    def fake_knowledge(semantic_input, adapter_name="local_csv", save_outputs=True):
        captured["adapter_name"] = adapter_name
        return {"knowledge_status": "not_found", "interaction_results": []}

    monkeypatch.setattr(service, "run_knowledge_retrieval", fake_knowledge)

    result = service.run_research_pipeline(
        input_type="text",
        text="plain test input",
        include_knowledge_retrieval=True,
        knowledge_adapter="neo4j",
        save_outputs=False,
    )

    assert result["status"] == "success"
    assert captured["adapter_name"] == "neo4j"
