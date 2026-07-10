from __future__ import annotations

from src.tool_importer import load_tool_function


def run_claim_detection(text: str) -> dict:
    detect_claim_keywords_tool = load_tool_function("claim_detection")
    return detect_claim_keywords_tool(text=text or "")
