from extraction.semantic_extraction_service import extract_semantic_information


def extract_semantic_information_tool(
    text: str,
    source_tool: str = "unknown",
    source_type: str = "text",
) -> dict:
    """
    此工具負責把四個 tools 產出的文字內容轉成結構化語意資料，
    供後續資料庫、知識圖譜與可信度分析 Agent 使用。

    後續最常被使用的欄位包括：
    - extracted_information.entities
    - extracted_information.claims
    - extracted_information.evidence_mentions
    - extracted_information.label_information
    """
    return extract_semantic_information(
        text=text,
        source_tool=source_tool,
        source_type=source_type,
        save_output=True,
    )
