"""Output handling module.

負責：
- 將 OCR 結果輸出到終端機
- 將辨識結果儲存成文字檔
"""

import csv
import json
from pathlib import Path
from config.settings import DEFAULT_OUTPUT_DIR, OUTPUT_EXTENSION, OUTPUT_SUFFIX


def print_text(text: str):
    """Print OCR result text to the terminal."""
    if text:
        print("\nOCR 辨識結果：")
        print(text)
    else:
        print("\nOCR 未辨識到文字。")


def save_text(image_path: str, text: str, mode: str = "none") -> str:
    """Save OCR result text to a file and return the saved path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(image_path).stem
    suffix = f"_{mode}" if mode != "none" else ""
    output_file = output_dir / f"{image_name}{suffix}{OUTPUT_SUFFIX}{OUTPUT_EXTENSION}"
    content = text if text else "未辨識到文字"

    with output_file.open("w", encoding="utf-8") as handle:
        handle.write(content)

    return str(output_file)


def save_openai_vision_text(image_path: str, text: str) -> str:
    """Save OpenAI Vision result text with a distinct filename."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(image_path).stem
    output_file = output_dir / f"{image_name}_openai_vision_result{OUTPUT_EXTENSION}"
    content = text if text else "未辨識到文字"

    with output_file.open("w", encoding="utf-8") as handle:
        handle.write(content)

    return str(output_file)


def save_openai_vision_json(image_path: str, payload: dict) -> str:
    """Save OpenAI Vision JSON result with a distinct filename."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(image_path).stem
    output_file = output_dir / f"{image_name}_openai_vision_result.json"

    with output_file.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)

    return str(output_file)


def save_openai_vision_batch_csv(image_records: list[dict]) -> str:
    """Save OpenAI Vision batch evaluation CSV report."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    report_file = output_dir / "openai_vision_evaluation_report.csv"
    fieldnames = [
        "image_name",
        "status",
        "recognized_characters",
        "result_text_file",
        "result_json_file",
        "error_message",
        "human_quality_note",
    ]

    with report_file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in image_records:
            writer.writerow({
                "image_name": record.get("image_name", ""),
                "status": record.get("status", ""),
                "recognized_characters": record.get("recognized_characters", 0),
                "result_text_file": record.get("result_text_file", ""),
                "result_json_file": record.get("result_json_file", ""),
                "error_message": record.get("error_message", ""),
                "human_quality_note": "",
            })

    return str(report_file)


def save_openai_vision_batch_markdown(folder_path: str, image_records: list[dict], failures: list[dict]) -> str:
    """Save OpenAI Vision batch evaluation Markdown report."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    report_file = output_dir / "openai_vision_evaluation_report.md"
    total_images = len(image_records)
    success_count = sum(1 for record in image_records if record.get("status") == "success")
    failure_count = sum(1 for record in image_records if record.get("status") == "failed")

    with report_file.open("w", encoding="utf-8") as handle:
        handle.write("# OpenAI Vision Batch Evaluation Report\n\n")
        handle.write("## 基本資訊\n")
        handle.write(f"- 評估資料夾：{folder_path}\n")
        handle.write(f"- 圖片總數：{total_images}\n")
        handle.write(f"- 成功分析：{success_count}\n")
        handle.write(f"- 失敗張數：{failure_count}\n\n")
        handle.write("## 各圖片分析摘要\n\n")
        handle.write("| 圖片 | 狀態 | 辨識字元數 | TXT 結果 | JSON 結果 |\n")
        handle.write("|---|---|---|---|---|\n")
        for record in image_records:
            image_name = record.get("image_name", "")
            status = record.get("status", "")
            recognized_characters = record.get("recognized_characters", 0)
            text_path = record.get("result_text_file", "")
            json_path = record.get("result_json_file", "")
            handle.write(
                f"| {image_name} | {status} | {recognized_characters} | {text_path} | {json_path} |\n"
            )

        handle.write("\n## 失敗項目\n")
        if failure_count == 0:
            handle.write("- 無\n\n")
        else:
            for failure in failures:
                handle.write(f"- {failure.get('image_name', '')}: {failure.get('error', '')}\n")
            handle.write("\n")

        handle.write("## 後續人工比較建議\n")
        handle.write("- 可將 OpenAI Vision 結果與先前 EasyOCR 結果比較\n")
        handle.write("- 特別觀察：\n")
        handle.write("  1. 產品名稱\n")
        handle.write("  2. 英文標籤\n")
        handle.write("  3. 成分或警語\n")
        handle.write("  4. 小字辨識\n")
        handle.write("  5. 圖片中的非文字雜訊是否較少\n")
        handle.write("- 後續可據此決定 image_tool 的主要引擎是否改為 openai_vision\n")

    return str(report_file)


def save_openai_vision_batch_json(payload: dict) -> str:
    """Save OpenAI Vision batch evaluation JSON report."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    report_file = output_dir / "openai_vision_evaluation_report.json"
    with report_file.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)

    return str(report_file)

    return str(report_file)


def save_comparison_summary(image_path: str, results: list[dict]) -> str:
    """Save a comparison summary of all modes and return the summary file path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(image_path).stem
    summary_file = output_dir / f"{image_name}_comparison_summary.txt"

    with summary_file.open("w", encoding="utf-8") as handle:
        handle.write("OCR Comparison Summary\n")
        handle.write(f"Image: {Path(image_path).name}\n\n")

        for result in results:
            evaluation = result.get("evaluation", {})
            handle.write(f"Mode: {result['mode']}\n")
            handle.write(f"Output: {result['output_path']}\n")
            handle.write(f"Average Confidence: {evaluation.get('average_confidence', 0):.2f}\n")
            handle.write(f"Weighted Confidence: {evaluation.get('weighted_confidence', 0):.2f}\n")
            handle.write(f"Valid Character Ratio: {evaluation.get('valid_character_ratio', 0):.2f}\n")
            handle.write(f"Final Score: {evaluation.get('final_score', 0):.2f}\n")
            handle.write(f"Recognized characters: {evaluation.get('recognized_characters', 0)}\n\n")

        handle.write("注意：字元數僅供粗略參考，不代表字元數最多就一定最準。\n")

    return str(summary_file)


def save_best_result(image_path: str, best_text: str) -> str:
    """Save the best OCR text result to a best_result file."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(image_path).stem
    output_file = output_dir / f"{image_name}_best_result{OUTPUT_EXTENSION}"
    content = best_text if best_text else "未辨識到文字"

    with output_file.open("w", encoding="utf-8") as handle:
        handle.write(content)

    return str(output_file)


def save_best_summary(
    image_path: str,
    best_mode: str,
    best_evaluation: dict,
    all_results: list[dict],
) -> str:
    """Save a best result summary file and return the summary file path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(image_path).stem
    summary_file = output_dir / f"{image_name}_best_summary{OUTPUT_EXTENSION}"

    with summary_file.open("w", encoding="utf-8") as handle:
        handle.write("OCR Best Result Summary\n")
        handle.write(f"Image: {Path(image_path).name}\n\n")
        handle.write(f"Selected Best Mode: {best_mode}\n")
        handle.write(f"Final Score: {best_evaluation.get('final_score', 0):.2f}\n")
        handle.write(f"Average Confidence: {best_evaluation.get('average_confidence', 0):.2f}\n")
        handle.write(f"Weighted Confidence: {best_evaluation.get('weighted_confidence', 0):.2f}\n")
        handle.write(f"Valid Character Ratio: {best_evaluation.get('valid_character_ratio', 0):.2f}\n")
        handle.write(f"Noise Ratio: {best_evaluation.get('noise_ratio', 0):.2f}\n")
        handle.write(f"Recognized Characters: {best_evaluation.get('recognized_characters', 0)}\n\n")
        handle.write("All Modes:\n")

        for result in all_results:
            evaluation = result.get("evaluation", {})
            handle.write(f"- {result['mode']}:\n")
            handle.write(f"  Final Score: {evaluation.get('final_score', 0):.2f}\n")
            handle.write(f"  Weighted Confidence: {evaluation.get('weighted_confidence', 0):.2f}\n")
            handle.write(f"  Valid Character Ratio: {evaluation.get('valid_character_ratio', 0):.2f}\n")
            handle.write("\n")

        handle.write(
            "Notes:\n- This score is a heuristic estimation, not a guarantee of OCR correctness.\n"
        )
        handle.write("- Final result should still be validated when high accuracy is required.\n")

    return str(summary_file)


def save_json_result(original_image_path: str, payload: dict, mode: str = "none", result_type: str = "single") -> str:
    """Save a standardized JSON result and return the saved path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    image_name = Path(original_image_path).stem
    if result_type == "best":
        output_file = output_dir / f"{image_name}_best_result.json"
    elif result_type == "single":
        suffix = f"_{mode}" if mode != "none" else ""
        output_file = output_dir / f"{image_name}{suffix}_result.json"
    else:
        output_file = output_dir / f"{image_name}_result.json"

    with output_file.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)

    return str(output_file)


def save_batch_evaluation_json(payload: dict) -> str:
    """Save batch evaluation JSON report and return the file path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    report_file = output_dir / "evaluation_report.json"
    with report_file.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)

    return str(report_file)


def save_evaluation_report_csv(image_records: list[dict]) -> str:
    """Save batch evaluation CSV report and return the file path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    report_file = output_dir / "evaluation_report.csv"
    fieldnames = [
        "image_name",
        "selected_mode",
        "best_score",
        "none_score",
        "upscale_score",
        "light_score",
        "strong_score",
        "none_avg_confidence",
        "upscale_avg_confidence",
        "light_avg_confidence",
        "strong_avg_confidence",
        "none_weighted_confidence",
        "upscale_weighted_confidence",
        "light_weighted_confidence",
        "strong_weighted_confidence",
        "none_characters",
        "upscale_characters",
        "light_characters",
        "strong_characters",
        "best_result_path",
        "best_summary_path",
        "human_best_mode",
        "match_human_judgment",
    ]

    with report_file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in image_records:
            row = {
                "image_name": record.get("image_name", ""),
                "selected_mode": record.get("selected_mode", ""),
                "best_score": record.get("best_score", ""),
                "none_score": record.get("mode_scores", {}).get("none", ""),
                "upscale_score": record.get("mode_scores", {}).get("upscale", ""),
                "light_score": record.get("mode_scores", {}).get("light", ""),
                "strong_score": record.get("mode_scores", {}).get("strong", ""),
                "none_avg_confidence": record.get("average_confidences", {}).get("none", ""),
                "upscale_avg_confidence": record.get("average_confidences", {}).get("upscale", ""),
                "light_avg_confidence": record.get("average_confidences", {}).get("light", ""),
                "strong_avg_confidence": record.get("average_confidences", {}).get("strong", ""),
                "none_weighted_confidence": record.get("weighted_confidences", {}).get("none", ""),
                "upscale_weighted_confidence": record.get("weighted_confidences", {}).get("upscale", ""),
                "light_weighted_confidence": record.get("weighted_confidences", {}).get("light", ""),
                "strong_weighted_confidence": record.get("weighted_confidences", {}).get("strong", ""),
                "none_characters": record.get("recognized_characters", {}).get("none", ""),
                "upscale_characters": record.get("recognized_characters", {}).get("upscale", ""),
                "light_characters": record.get("recognized_characters", {}).get("light", ""),
                "strong_characters": record.get("recognized_characters", {}).get("strong", ""),
                "best_result_path": record.get("best_result_path", ""),
                "best_summary_path": record.get("best_summary_path", ""),
                "human_best_mode": "",
                "match_human_judgment": "",
            }
            writer.writerow(row)

    return str(report_file)


def save_evaluation_report_md(folder_path: str, image_records: list[dict], failures: list[dict]) -> str:
    """Save batch evaluation markdown report and return the file path."""
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    report_file = output_dir / "evaluation_report.md"
    total_images = len(image_records) + len(failures)
    success_count = len(image_records)
    failure_count = len(failures)

    mode_counts = {"none": 0, "upscale": 0, "light": 0, "strong": 0}
    for record in image_records:
        mode_counts[record.get("selected_mode", "")] += 1

    with report_file.open("w", encoding="utf-8") as handle:
        handle.write("# OCR Batch Evaluation Report\n\n")
        handle.write("## 基本資訊\n")
        handle.write(f"- 評估圖片資料夾：{folder_path}\n")
        handle.write(f"- 圖片總數：{total_images}\n")
        handle.write(f"- 成功分析張數：{success_count}\n")
        handle.write(f"- 失敗張數：{failure_count}\n\n")

        handle.write("## 自動選擇模式統計\n")
        for mode, count in mode_counts.items():
            handle.write(f"- {mode}：{count} 張\n")
        handle.write("\n")

        handle.write("## 各圖片摘要表格\n")
        handle.write("| 圖片 | 系統選擇模式 | 最佳分數 | none | upscale | light | strong |\n")
        handle.write("|---|---|---|---|---|---|---|\n")
        for record in image_records:
            handle.write(
                f"| {record.get('image_name', '')} | {record.get('selected_mode', '')} | {record.get('best_score', 0):.2f} | "
                f"{record.get('mode_scores', {}).get('none', 0):.2f} | {record.get('mode_scores', {}).get('upscale', 0):.2f} | "
                f"{record.get('mode_scores', {}).get('light', 0):.2f} | {record.get('mode_scores', {}).get('strong', 0):.2f} |\n"
            )
        handle.write("\n")

        handle.write("## 人工驗證說明\n")
        handle.write("- 可打開 `outputs/evaluation_report.csv`\n")
        handle.write("- 在 `human_best_mode` 欄位人工填入自己判斷的最佳模式\n")
        handle.write("- 在 `match_human_judgment` 欄位填入 `Y` 或 `N`\n")
        handle.write("- 後續可用此資料檢查自動選擇邏輯是否可靠\n\n")

        handle.write("## 注意事項\n")
        handle.write("- 分數是啟發式評估，不代表絕對正確。\n")
        handle.write("- 最終仍需透過人工比對確認。\n")
        handle.write("- 若某些圖片系統選擇與人工判斷差異大，之後可用來微調評分公式。\n\n")

        if failures:
            handle.write("## 失敗項目\n")
            for failure in failures:
                handle.write(
                    f"- {failure.get('image_name', '')}: {failure.get('error', '')}\n"
                )
            handle.write("\n")

    return str(report_file)


def save_evaluation_errors(failures: list[dict]) -> str:
    """Save a simple evaluation errors file and return the file path."""
    if not failures:
        return ""

    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    error_file = output_dir / "evaluation_errors.txt"

    with error_file.open("w", encoding="utf-8") as handle:
        for failure in failures:
            handle.write(f"{failure.get('image_name', '')}: {failure.get('error', '')}\n")

    return str(error_file)
