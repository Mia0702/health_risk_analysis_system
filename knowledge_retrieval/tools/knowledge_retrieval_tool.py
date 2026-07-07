from __future__ import annotations

from src.knowledge_retrieval_service import retrieve_health_interactions


def retrieve_health_interactions_tool(extracted_information: dict) -> dict:
    """Retrieve health interactions from a local CSV knowledge source.

    Input should be Semantic Extraction output's extracted_information.
    The first version only searches food/drug/supplement contraindications
    and interactions. Not finding a result does not mean the item is safe.
    """
    return retrieve_health_interactions(
        extracted_information=extracted_information,
        adapter_name="local_csv",
        save_outputs=True,
    )
