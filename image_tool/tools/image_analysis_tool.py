"""Agent-friendly tool wrapper for OpenAI Vision image analysis."""

from src.image_analysis_service import analyze_image


def analyze_product_image_tool(image_path: str) -> dict:
    """Analyze an image with OpenAI Vision and return the standardized result payload."""
    return analyze_image(
        image_path=image_path,
        engine="openai_vision",
        save_outputs=True,
    )
