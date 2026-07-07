from src.link_analysis_service import analyze_link


def analyze_link_tool(url: str) -> dict:
    """Extract main text content from a webpage URL.

    This tool turns a webpage link into normalized text output that can be
    passed to a later semantic_extraction module. The most commonly used field
    is result["content"]["text"].
    """
    return analyze_link(url, save_outputs=True)
