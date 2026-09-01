"""Result formatter module.

負責將 OCR 分析結果整理為標準化 JSON payload。
"""

from pathlib import Path


def _build_input_block(image_path: str) -> dict:
    image_file = Path(image_path)
    return {
        "type": "image",
        "file_name": image_file.name,
        "file_path": str(image_path),
    }


def _build_analysis_block(engine: str, strategy: str, selected_mode: str, score: float) -> dict:
    return {
        "engine": engine,
        "strategy": strategy,
        "selected_mode": selected_mode,
        "score": float(score),
    }


def _build_ocr_result_block(text: str, evaluation: dict) -> dict:
    return {
        "text": text,
        "recognized_characters": int(evaluation.get("recognized_characters", 0)),
        "average_confidence": float(evaluation.get("average_confidence", 0.0)),
        "weighted_confidence": float(evaluation.get("weighted_confidence", 0.0)),
        "valid_character_ratio": float(evaluation.get("valid_character_ratio", 0.0)),
        "noise_ratio": float(evaluation.get("noise_ratio", 0.0)),
    }


def _build_mode_evaluation_block(evaluation: dict) -> dict:
    return {
        "score": float(evaluation.get("final_score", 0.0)),
        "average_confidence": float(evaluation.get("average_confidence", 0.0)),
        "weighted_confidence": float(evaluation.get("weighted_confidence", 0.0)),
        "valid_character_ratio": float(evaluation.get("valid_character_ratio", 0.0)),
        "noise_ratio": float(evaluation.get("noise_ratio", 0.0)),
        "recognized_characters": int(evaluation.get("recognized_characters", 0)),
    }


def build_best_result_payload(
    image_path: str,
    selected_mode: str,
    best_text: str,
    best_evaluation: dict,
    mode_results: list[dict],
    output_files: dict,
    engine: str = "easyocr",
    strategy: str = "auto_select",
) -> dict:
    """Build standardized payload for a best-auto-select OCR result."""
    mode_evaluations = {
        result["mode"]: _build_mode_evaluation_block(result.get("evaluation", {}))
        for result in mode_results
    }

    return {
        "status": "success",
        "input": _build_input_block(image_path),
        "analysis": _build_analysis_block(engine, strategy, selected_mode, best_evaluation.get("final_score", 0.0)),
        "ocr_result": _build_ocr_result_block(best_text, best_evaluation),
        "mode_evaluations": mode_evaluations,
        "outputs": {
            "best_text_file": output_files.get("best_text_file"),
            "best_summary_file": output_files.get("best_summary_file"),
            "best_json_file": output_files.get("best_json_file"),
        },
    }


def build_single_mode_result_payload(
    image_path: str,
    mode: str,
    text: str,
    evaluation: dict,
    output_files: dict,
    engine: str = "easyocr",
    strategy: str = "single_mode",
) -> dict:
    """Build standardized payload for a single-mode OCR result."""
    mode_evaluations = {
        mode: _build_mode_evaluation_block(evaluation or {})
    }

    return {
        "status": "success",
        "input": _build_input_block(image_path),
        "analysis": _build_analysis_block(engine, strategy, mode, evaluation.get("final_score", 0.0) if evaluation else 0.0),
        "ocr_result": _build_ocr_result_block(text, evaluation or {}),
        "mode_evaluations": mode_evaluations,
        "outputs": {
            "text_file": output_files.get("text_file"),
            "json_file": output_files.get("json_file"),
        },
    }


def _build_openai_vision_analysis_block(model: str) -> dict:
    return {
        "engine": "openai_vision",
        "strategy": "direct_vision_analysis",
        "model": model,
    }


def _build_openai_vision_ocr_result_block(text: str, evaluation: dict) -> dict:
    return {
        "text": text,
        "recognized_characters": int(evaluation.get("recognized_characters", 0)),
        "average_confidence": None,
        "weighted_confidence": None,
        "valid_character_ratio": None,
        "noise_ratio": None,
    }


def build_openai_vision_result_payload(
    image_path: str,
    text: str,
    evaluation: dict,
    output_files: dict,
    model: str = "gpt-5.4-mini",
    visual_domain: str | None = None,
    visual_domain_reason: str | None = None,
) -> dict:
    return {
        "status": "success",
        "input": _build_input_block(image_path),
        "analysis": _build_openai_vision_analysis_block(model),
        "ocr_result": _build_openai_vision_ocr_result_block(text, evaluation or {}),
        "mode_evaluations": None,
        # RA-3 Section 3：Image Domain Gate 用的場景分類 hint，來自同一次
        # 既有的 Vision 呼叫（見 openai_vision_engine.py），不是另外多打
        # 的 API call；沒有值時（例如非 openai_vision 引擎）固定是 None，
        # 呼叫端必須容忍缺值。
        "visual_domain_hint": (
            {"domain": visual_domain, "reason": visual_domain_reason}
            if visual_domain is not None
            else None
        ),
        "outputs": {
            "result_text_file": output_files.get("result_text_file"),
            "result_json_file": output_files.get("result_json_file"),
        },
    }


def build_openai_vision_batch_report_payload(
    folder_path: str,
    image_records: list[dict],
    failures: list[dict],
    output_files: dict,
) -> dict:
    return {
        "status": "success",
        "engine": "openai_vision",
        "evaluation_folder": str(folder_path),
        "summary": {
            "total_images": len(image_records),
            "successful_images": sum(1 for record in image_records if record.get("status") == "success"),
            "failed_images": sum(1 for record in image_records if record.get("status") == "failed"),
        },
        "results": [
            {
                "image_name": record.get("image_name"),
                "image_path": record.get("image_path"),
                "status": record.get("status"),
                "recognized_characters": record.get("recognized_characters", 0),
                "result_text_file": record.get("result_text_file"),
                "result_json_file": record.get("result_json_file"),
                "error_message": record.get("error_message"),
            }
            for record in image_records
        ],
        "errors": [
            {
                "image_name": failure.get("image_name"),
                "image_path": failure.get("image_path"),
                "error_message": failure.get("error"),
            }
            for failure in failures
        ],
        "outputs": {
            "report_csv_file": output_files.get("report_csv_file"),
            "report_md_file": output_files.get("report_md_file"),
            "report_json_file": output_files.get("report_json_file"),
        },
    }


def build_batch_evaluation_payload(
    folder_path: str,
    image_records: list[dict],
    failures: list[dict],
    output_files: dict,
) -> dict:
    """Build standardized payload for a batch folder evaluation."""
    selected_mode_counts = {"none": 0, "upscale": 0, "light": 0, "strong": 0}
    for record in image_records:
        selected_mode = record.get("selected_mode")
        if selected_mode in selected_mode_counts:
            selected_mode_counts[selected_mode] += 1

    return {
        "status": "success",
        "evaluation_folder": str(folder_path),
        "summary": {
            "total_images": len(image_records) + len(failures),
            "successful_images": len(image_records),
            "failed_images": len(failures),
            "selected_mode_counts": selected_mode_counts,
        },
        "outputs": {
            "report_csv_file": output_files.get("report_csv_file"),
            "report_md_file": output_files.get("report_md_file"),
            "report_json_file": output_files.get("report_json_file"),
            "error_file": output_files.get("error_file"),
        },
        "results": [
            {
                "image_name": record.get("image_name"),
                "selected_mode": record.get("selected_mode"),
                "best_score": record.get("best_score"),
                "best_result_json_file": record.get("best_result_json_file"),
                "best_result_text_file": record.get("best_result_path"),
                "mode_scores": record.get("mode_scores", {}),
            }
            for record in image_records
        ],
        "errors": [
            {
                "image_name": failure.get("image_name"),
                "image_path": failure.get("image_path"),
                "error_message": failure.get("error"),
            }
            for failure in failures
        ],
    }
