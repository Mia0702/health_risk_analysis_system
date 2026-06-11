"""Batch evaluator module.

負責：
- 針對多張圖片執行四種前處理模式的 OCR 評估
- 自動選出每張圖片的最佳結果
- 產出整體 CSV / Markdown 報告
- 記錄失敗項目，避免中斷整體流程
"""

from pathlib import Path
from typing import List

from src.image_loader import load_image
from src.image_preprocess import preprocess_image
from src.ocr_engine import extract_ocr_items_from_image
from src.output_handler import (
    save_best_result,
    save_best_summary,
    save_comparison_summary,
    save_evaluation_report_csv,
    save_evaluation_report_md,
    save_evaluation_errors,
    save_batch_evaluation_json,
    save_json_result,
    save_text,
    save_openai_vision_text,
)
from src.result_evaluator import evaluate_ocr_result, select_best_result
from src.result_formatter import (
    build_best_result_payload,
    build_batch_evaluation_payload,
    build_single_mode_result_payload,
)
from src.text_processor import process_ocr_items
from config.settings import SUPPORTED_IMAGE_EXTENSIONS


def run_ocr_pipeline(image_path: str, mode: str, evaluate: bool = False, engine: str = "easyocr") -> dict:
    """Run the full OCR pipeline for a given mode and return detailed result data."""
    if engine == "easyocr":
        processed_image = preprocess_image(image_path, mode)
    else:
        processed_image = image_path

    ocr_items = extract_ocr_items_from_image(processed_image, engine=engine)
    final_text = process_ocr_items(ocr_items)

    if engine == "openai_vision":
        output_path = save_openai_vision_text(image_path, final_text)
    else:
        output_path = save_text(image_path, final_text, mode)

    evaluation = evaluate_ocr_result(ocr_items, final_text) if evaluate else None

    return {
        "mode": mode,
        "processed_image": processed_image,
        "ocr_items": ocr_items,
        "text": final_text,
        "output_path": output_path,
        "evaluation": evaluation,
    }


def compare_all_for_image(image_path: str) -> dict:
    """Run all modes for one image and save comparison files."""
    modes = ["none", "upscale", "light", "strong"]
    mode_results = []

    for mode in modes:
        result = run_ocr_pipeline(image_path, mode, evaluate=True)
        mode_results.append(result)

    comparison_summary_path = save_comparison_summary(image_path, mode_results)
    best_result = select_best_result(mode_results)
    best_result_path = save_best_result(image_path, best_result["text"])
    best_summary_path = save_best_summary(
        image_path,
        best_result["mode"],
        best_result["evaluation"],
        mode_results,
    )

    best_json_payload = build_best_result_payload(
        image_path=image_path,
        selected_mode=best_result["mode"],
        best_text=best_result["text"],
        best_evaluation=best_result["evaluation"],
        mode_results=mode_results,
        output_files={
            "best_text_file": best_result_path,
            "best_summary_file": best_summary_path,
            "best_json_file": None,
        },
    )
    best_json_path = save_json_result(image_path, best_json_payload, result_type="best")
    best_json_payload["outputs"]["best_json_file"] = best_json_path

    # Save again with json path filled in
    save_json_result(image_path, best_json_payload, result_type="best")

    return {
        "mode_results": mode_results,
        "comparison_summary_path": comparison_summary_path,
        "best_result": best_result,
        "best_result_path": best_result_path,
        "best_summary_path": best_summary_path,
        "best_json_path": best_json_path,
    }


def _is_supported_image_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS


def evaluate_folder(folder_path: str) -> dict:
    """Evaluate a folder of images and produce batch reports."""
    folder = Path(folder_path)
    if not folder.exists():
        raise FileNotFoundError(f"資料夾不存在：{folder_path}")
    if not folder.is_dir():
        raise ValueError(f"指定路徑不是資料夾：{folder_path}")

    image_paths = sorted([p for p in folder.iterdir() if _is_supported_image_file(p)])
    if not image_paths:
        raise ValueError(f"資料夾內未找到支援格式的圖片：{folder_path}")

    image_records = []
    failures = []

    for image_path in image_paths:
        try:
            load_image(str(image_path))
            compare_result = compare_all_for_image(str(image_path))
            best = compare_result["best_result"]
            evaluations = {res["mode"]: res["evaluation"] for res in compare_result["mode_results"]}

            record = {
                "image_name": image_path.name,
                "image_path": str(image_path),
                "selected_mode": best["mode"],
                "best_score": best["evaluation"]["final_score"],
                "best_result_path": compare_result["best_result_path"],
                "best_summary_path": compare_result["best_summary_path"],
                "best_result_json_file": compare_result.get("best_json_path"),
                "mode_scores": {
                    mode: evaluations[mode]["final_score"] for mode in evaluations
                },
                "average_confidences": {
                    mode: evaluations[mode]["average_confidence"] for mode in evaluations
                },
                "weighted_confidences": {
                    mode: evaluations[mode]["weighted_confidence"] for mode in evaluations
                },
                "recognized_characters": {
                    mode: evaluations[mode]["recognized_characters"] for mode in evaluations
                },
            }
            image_records.append(record)
        except Exception as error:
            failures.append({"image_name": image_path.name, "error": str(error)})

    report_csv_path = save_evaluation_report_csv(image_records)
    report_md_path = save_evaluation_report_md(str(folder), image_records, failures)
    error_path = save_evaluation_errors(failures) if failures else ""

    report_json_payload = build_batch_evaluation_payload(
        folder_path=str(folder),
        image_records=image_records,
        failures=failures,
        output_files={
            "report_csv_file": report_csv_path,
            "report_md_file": report_md_path,
            "report_json_file": None,
            "error_file": error_path,
        },
    )
    report_json_path = save_batch_evaluation_json(report_json_payload)
    report_json_payload["outputs"]["report_json_file"] = report_json_path

    # Save again with json path filled in
    save_batch_evaluation_json(report_json_payload)

    return {
        "processed_images": len(image_records),
        "failed_images": len(failures),
        "report_csv_path": report_csv_path,
        "report_md_path": report_md_path,
        "report_json_path": report_json_path,
        "error_path": error_path,
        "failures": failures,
    }
