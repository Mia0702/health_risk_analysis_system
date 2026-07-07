from __future__ import annotations

from src.research_pipeline_service import run_research_pipeline


def analyze_multimodal_input_tool(
    input_type: str,
    text: str | None = None,
    image_path: str | None = None,
    audio_path: str | None = None,
    url: str | None = None,
    include_link_images: bool = False,
    include_knowledge_retrieval: bool = False,
) -> dict:
    """Run the first-stage multimodal research pipeline.

    This tool calls the matching source tool based on input_type, then sends the
    extracted analysis text to semantic_extraction.

    Link input can optionally enable embedded image analysis with
    include_link_images=True. When enabled, the pipeline downloads candidate
    images from link_tool, analyzes them with image_tool using OpenAI Vision,
    runs semantic_extraction on the OCR text, and stores a combined semantic
    result in result["combined_semantic_result"].

    Later database, knowledge graph, credibility analysis, and reporting agents
    can read: result["semantic_extraction_stage"]["semantic_result"]["extracted_information"]
    and result["combined_semantic_result"].

    When enabled, this tool will query health interaction knowledge based on Semantic Extraction results.
    查不到不代表安全。第一版資料來自 Local CSV Adapter.
    """
    return run_research_pipeline(
        input_type=input_type,
        text=text,
        image_path=image_path,
        audio_path=audio_path,
        url=url,
        include_link_images=include_link_images,
        include_knowledge_retrieval=include_knowledge_retrieval,
    )
