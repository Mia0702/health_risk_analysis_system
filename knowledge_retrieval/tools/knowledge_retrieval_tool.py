from __future__ import annotations

from src.knowledge_retrieval_service import retrieve_health_interactions


def retrieve_health_interactions_tool(
    extracted_information: dict,
    adapter_name: str = "local_csv",
    save_outputs: bool = True,
) -> dict:
    """Retrieve health interactions from the selected knowledge source.

    Input should be Semantic Extraction output's extracted_information.
    Not finding a result does not mean the item is safe.
    """
    return retrieve_health_interactions(
        extracted_information=extracted_information,
        adapter_name=adapter_name,
        save_outputs=save_outputs,
    )
