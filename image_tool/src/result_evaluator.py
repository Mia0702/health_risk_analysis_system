"""OCR result evaluator module.

負責：
- 根據 OCR 文字與信心計算品質分數
- 選出最佳 OCR 模式結果
"""

import re
from typing import Any, Dict, List

from config.settings import OCR_SCORE_WEIGHTS

VALID_CHAR_PATTERN = re.compile(
    r"[A-Za-z0-9\u4e00-\u9fff\u3400-\u4dbf\s\.,，。:：/()（）\-*%+&]"
)


def _clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(value, maximum))


def evaluate_ocr_result(ocr_items: List[Dict[str, Any]], final_text: str) -> Dict[str, Any]:
    """Evaluate OCR result quality and return scoring metrics."""
    confidences = []
    for item in ocr_items:
        if not item.get("text"):
            continue
        confidence = item.get("confidence")
        if not isinstance(confidence, (int, float)):
            confidence = 0.0
        confidences.append(confidence)

    average_confidence = sum(confidences) / len(confidences) if confidences else 0.0

    weighted_numerator = 0.0
    weighted_denominator = 0
    for item in ocr_items:
        text = item.get("text", "")
        if not text:
            continue
        length = len(text)
        confidence = item.get("confidence")
        if not isinstance(confidence, (int, float)):
            confidence = 0.0
        weighted_numerator += length * confidence
        weighted_denominator += length
    weighted_confidence = (
        weighted_numerator / weighted_denominator if weighted_denominator else 0.0
    )

    cleaned_text = final_text.replace("\n", "")
    recognized_characters = len(cleaned_text)
    valid_chars = sum(1 for char in cleaned_text if VALID_CHAR_PATTERN.match(char))
    valid_character_ratio = (
        valid_chars / recognized_characters if recognized_characters else 0.0
    )
    noise_ratio = 1.0 - valid_character_ratio if recognized_characters else 0.0
    empty_penalty = 1.0 if recognized_characters == 0 else 0.0

    weights = OCR_SCORE_WEIGHTS
    final_score = (
        weighted_confidence * weights["weighted_confidence"]
        + average_confidence * weights["average_confidence"]
        + valid_character_ratio * weights["valid_character_ratio"]
        - noise_ratio * weights["noise_ratio_penalty"]
    )

    if recognized_characters == 0:
        final_score = 0.0

    final_score = _clamp(final_score)

    return {
        "average_confidence": average_confidence,
        "weighted_confidence": weighted_confidence,
        "recognized_characters": recognized_characters,
        "valid_character_ratio": valid_character_ratio,
        "noise_ratio": noise_ratio,
        "empty_penalty": empty_penalty,
        "final_score": final_score,
    }


def select_best_result(mode_results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Select the best OCR mode result from evaluated mode results."""
    best_result = None
    for result in mode_results:
        evaluation = result.get("evaluation")
        if evaluation is None:
            continue
        if best_result is None or evaluation["final_score"] > best_result["evaluation"]["final_score"]:
            best_result = result
    if best_result is None:
        raise ValueError("無可用的評分結果來選擇最佳模式。")
    return best_result
