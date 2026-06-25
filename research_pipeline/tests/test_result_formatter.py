from src.result_formatter import build_pipeline_success_payload


def test_pipeline_success_payload_structure():
    payload = build_pipeline_success_payload(
        input_type="text",
        original_input={"text": "hello"},
        tool_name="text_tool",
        tool_result={"content": {"text": "hello"}},
        analysis_text="hello",
        semantic_result={"extracted_information": {"claims": []}},
        pipeline_json_file="outputs/test_pipeline_result.json",
    )

    assert payload["status"] == "success"
    assert payload["pipeline"]["name"] == "research_pipeline_v2"
    assert payload["pipeline"]["input_type"] == "text"
    assert payload["pipeline"]["include_knowledge_retrieval"] is False
    assert payload["original_input"] == {"text": "hello"}
    assert payload["tool_stage"]["tool_name"] == "text_tool"
    assert payload["tool_stage"]["analysis_text"] == "hello"
    assert "semantic_result" in payload["semantic_extraction_stage"]
    assert payload["knowledge_retrieval_stage"]["enabled"] is False
    assert payload["outputs"]["pipeline_json_file"] == "outputs/test_pipeline_result.json"
