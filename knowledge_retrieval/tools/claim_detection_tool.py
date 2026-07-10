from __future__ import annotations

from src.claim_detector import detect_claim_keywords


def detect_claim_keywords_tool(text: str) -> dict:
    """Detect suspicious claim keywords in text.

    The result is an initial keyword-based signal only. A not_found result does
    not mean the content is safe.
    """
    return detect_claim_keywords(text=text)
