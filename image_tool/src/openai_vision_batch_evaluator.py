"""OpenAI Vision batch evaluator module.

負責：
- 接收資料夾路徑
- 掃描支援圖片
- 逐張呼叫 OpenAI Vision 分析
- 彙整每張結果
- 產生整體 CSV / Markdown / JSON 報告
"""

from pathlib import Path

from src.image_analysis_service import analyze_image
from src.output_handler import (
    save_openai_vision_batch_csv,
    save_openai_vision_batch_json,
    save_openai_vision_batch_markdown,
)
from src.result_formatter import build_openai_vision_batch_report_payload
from config.settings import SUPPORTED_IMAGE_EXTENSIONS


def _is_supported_image_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS


def evaluate_openai_vision_folder(folder_path: str) -> dict:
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
        image_name = image_path.name
        try:
            result = analyze_image(str(image_path), engine="openai_vision", save_outputs=True)
            if result.get("status") == "failed":
                raise RuntimeError(result.get("error_message", "OpenAI Vision analysis failed."))

            record = {
                "image_name": image_name,
                "image_path": str(image_path),
                "status": "success",
                "recognized_characters": result["ocr_result"]["recognized_characters"],
                "result_text_file": result["outputs"]["result_text_file"],
                "result_json_file": result["outputs"]["result_json_file"],
                "error_message": None,
            }
            image_records.append(record)
        except Exception as error:
            error_message = str(error)
            failures.append({
                "image_name": image_name,
                "image_path": str(image_path),
                "error": error_message,
            })
            image_records.append({
                "image_name": image_name,
                "image_path": str(image_path),
                "status": "failed",
                "recognized_characters": 0,
                "result_text_file": None,
                "result_json_file": None,
                "error_message": error_message,
            })

    report_csv_path = save_openai_vision_batch_csv(image_records)
    report_md_path = save_openai_vision_batch_markdown(str(folder), image_records, failures)
    report_json_payload = build_openai_vision_batch_report_payload(
        folder_path=str(folder),
        image_records=image_records,
        failures=failures,
        output_files={
            "report_csv_file": report_csv_path,
            "report_md_file": report_md_path,
            "report_json_file": None,
        },
    )
    report_json_path = save_openai_vision_batch_json(report_json_payload)
    report_json_payload["outputs"]["report_json_file"] = report_json_path
    save_openai_vision_batch_json(report_json_payload)

    return {
        "results": image_records,
        "successful_images": sum(1 for record in image_records if record.get("status") == "success"),
        "failed_images": sum(1 for record in image_records if record.get("status") == "failed"),
        "report_csv_path": report_csv_path,
        "report_md_path": report_md_path,
        "report_json_path": report_json_path,
    }
