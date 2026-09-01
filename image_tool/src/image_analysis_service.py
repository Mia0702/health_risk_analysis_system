"""Image analysis service layer.

此模組提供 image_tool 的核心分析服務函式，讓其他 Python 模組與 Agent 直接呼叫。
"""

from pathlib import Path
from typing import Optional

from src.image_loader import load_image
from src.image_preprocess import preprocess_image
from src.ocr_engine import extract_ocr_items_from_image
from src.output_handler import (
    save_best_result,
    save_best_summary,
    save_json_result,
    save_openai_vision_json,
    save_openai_vision_text,
    save_text,
)
from src.result_evaluator import evaluate_ocr_result, select_best_result
from src.result_formatter import (
    build_best_result_payload,
    build_openai_vision_result_payload,
    build_single_mode_result_payload,
)
from src.text_processor import process_ocr_items
from config.settings import OPENAI_VISION_MODEL, SUPPORTED_ENGINES


def analyze_image(
    image_path: str,
    engine: str = "openai_vision",
    mode: str = "none",
    auto_select: bool = False,
    save_outputs: bool = True,
) -> dict:
    """Analyze an image with the selected OCR engine and return a standardized payload."""
    engine = engine.lower()
    print(f"[DEBUG] analyze_image engine = {engine}")
    if engine not in SUPPORTED_ENGINES:
        raise ValueError(f"Unsupported engine: {engine}")

    valid_image_path = load_image(image_path)

    if engine == "openai_vision":
        return _analyze_openai_vision(valid_image_path, save_outputs=save_outputs)

    if auto_select:
        return _analyze_easyocr_auto_select(valid_image_path, save_outputs=save_outputs)

    return _analyze_easyocr_single_mode(valid_image_path, mode, save_outputs=save_outputs)


def _build_failure_payload(image_path: str, engine: str, error_message: str) -> dict:
    return {
        "status": "failed",
        "input": {
            "type": "image",
            "file_name": Path(image_path).name,
            "file_path": str(image_path),
        },
        "analysis": {
            "engine": engine,
            "strategy": "failed_analysis",
            "model": None,
        },
        "ocr_result": {
            "text": "",
            "recognized_characters": 0,
            "average_confidence": None,
            "weighted_confidence": None,
            "valid_character_ratio": None,
            "noise_ratio": None,
        },
        "mode_evaluations": None,
        "outputs": {
            "result_text_file": None,
            "result_json_file": None,
        },
        "error_message": error_message,
    }


def _analyze_openai_vision(image_path: str, save_outputs: bool = True) -> dict:
    try:
        ocr_items = extract_ocr_items_from_image(image_path, engine="openai_vision")

        # RA-3 Section 3：ocr_items 現在一定至少有一筆（見
        # extract_ocr_items_from_openai_vision() 的說明），「沒有文字」跟
        # 「圖片本身無法判讀（反光/模糊/過暗/截斷）」是兩件不同的事——只有
        # is_readable=False 才是真正需要使用者重拍的品質問題，不能因為
        # 畫面單純沒有文字（例如美甲／風景照片）就一律當成 needs_retake，
        # 那樣會把 visual_domain 判斷結果一起丟掉。
        if not ocr_items or not ocr_items[0].get("is_readable", True):
            quality_note = ocr_items[0].get("quality_note") if ocr_items else "圖片無法辨識"
            quality_issue = ocr_items[0].get("quality_issue") if ocr_items else "unknown"
            return {
                "status": "needs_retake",
                "input": {"type": "image", "file_name": Path(image_path).name, "file_path": str(image_path)},
                "quality_issue": quality_issue,
                "quality_note": quality_note,
            }

        text = process_ocr_items(ocr_items)
        evaluation = {"recognized_characters": len(text.replace("\n", ""))}
        payload = build_openai_vision_result_payload(
            image_path=image_path, text=text, evaluation=evaluation,
            output_files={"result_text_file": None, "result_json_file": None},
            model=OPENAI_VISION_MODEL,
            visual_domain=ocr_items[0].get("visual_domain"),
            visual_domain_reason=ocr_items[0].get("visual_domain_reason"),
        )

        if save_outputs:
            text_path = save_openai_vision_text(image_path, text)
            payload["outputs"]["result_text_file"] = text_path
            json_path = save_openai_vision_json(image_path, payload)
            payload["outputs"]["result_json_file"] = json_path

        return payload
    except Exception as error:
        return _build_failure_payload(image_path, "openai_vision", str(error))


def _analyze_easyocr_single_mode(image_path: str, mode: str, save_outputs: bool = True) -> dict:
    if mode not in ["none", "upscale", "light", "strong"]:
        raise ValueError(f"Unsupported mode: {mode}")

    try:
        processed_image = preprocess_image(image_path, mode)
        ocr_items = extract_ocr_items_from_image(processed_image, engine="easyocr")
        text = process_ocr_items(ocr_items)
        evaluation = evaluate_ocr_result(ocr_items, text)

        payload = build_single_mode_result_payload(
            image_path=image_path,
            mode=mode,
            text=text,
            evaluation=evaluation,
            output_files={
                "text_file": None,
                "json_file": None,
            },
            engine="easyocr",
        )

        if save_outputs:
            text_path = save_text(image_path, text, mode)
            payload["outputs"]["text_file"] = text_path
            json_path = save_json_result(image_path, payload, mode=mode, result_type="single")
            payload["outputs"]["json_file"] = json_path

        return payload
    except Exception as error:
        return _build_failure_payload(image_path, "easyocr", str(error))


def _analyze_easyocr_auto_select(image_path: str, save_outputs: bool = True) -> dict:
    modes = ["none", "upscale", "light", "strong"]
    mode_results = []

    try:
        for mode in modes:
            processed_image = preprocess_image(image_path, mode)
            ocr_items = extract_ocr_items_from_image(processed_image, engine="easyocr")
            text = process_ocr_items(ocr_items)
            evaluation = evaluate_ocr_result(ocr_items, text)
            mode_results.append(
                {
                    "mode": mode,
                    "text": text,
                    "evaluation": evaluation,
                }
            )

        best_result = select_best_result(mode_results)
        payload = build_best_result_payload(
            image_path=image_path,
            selected_mode=best_result["mode"],
            best_text=best_result["text"],
            best_evaluation=best_result["evaluation"],
            mode_results=mode_results,
            output_files={
                "best_text_file": None,
                "best_summary_file": None,
                "best_json_file": None,
            },
            engine="easyocr",
            strategy="auto_select",
        )

        if save_outputs:
            best_text_path = save_best_result(image_path, best_result["text"])
            best_summary_path = save_best_summary(
                image_path,
                best_result["mode"],
                best_result["evaluation"],
                mode_results,
            )
            payload["outputs"]["best_text_file"] = best_text_path
            payload["outputs"]["best_summary_file"] = best_summary_path
            best_json_path = save_json_result(image_path, payload, result_type="best")
            payload["outputs"]["best_json_file"] = best_json_path

        return payload
    except Exception as error:
        return _build_failure_payload(image_path, "easyocr", str(error))
