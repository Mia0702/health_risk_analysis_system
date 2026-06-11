import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from input_router import detect_text_input_type
from researcher_agent import (
    analyze_user_image,
    analyze_user_speech,
    analyze_user_text_or_link,
)
from report_agent import generate_demo_report
from templates import build_risk_report_flex
from app_config import LINE_DEMO_OUTPUT_DIR


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def build_output_paths(input_type: str) -> dict:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return {
        "latest_pipeline": LINE_DEMO_OUTPUT_DIR / "latest_pipeline_result.json",
        "latest_report": LINE_DEMO_OUTPUT_DIR / "latest_report.json",
        "latest_flex": LINE_DEMO_OUTPUT_DIR / "flex_preview.json",
        "history_pipeline": LINE_DEMO_OUTPUT_DIR / f"{timestamp}_{input_type}_pipeline_result.json",
        "history_report": LINE_DEMO_OUTPUT_DIR / f"{timestamp}_{input_type}_report.json",
        "history_flex": LINE_DEMO_OUTPUT_DIR / f"{timestamp}_{input_type}_flex_preview.json",
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="本地測試 line_demo_app，模擬文字、網址、圖片或語音輸入。"
    )
    parser.add_argument("--text", help="要分析的文字或網址")
    parser.add_argument("--image", help="要分析的本地圖片路徑")
    parser.add_argument("--audio", help="要分析的本地音訊路徑")
    args = parser.parse_args()

    provided_inputs = [value for value in [args.text, args.image, args.audio] if value]
    if len(provided_inputs) != 1:
        parser.print_help()
        raise SystemExit("\n請提供 --text、--image 或 --audio 其中一個參數。")

    if args.image:
        input_type = "image"
        image_path = Path(args.image).expanduser()
        if not image_path.is_absolute():
            image_path = (Path.cwd() / image_path).resolve()
        pipeline_result = analyze_user_image(str(image_path))
    elif args.audio:
        input_type = "speech"
        audio_path = Path(args.audio).expanduser()
        if not audio_path.is_absolute():
            audio_path = (Path.cwd() / audio_path).resolve()
        pipeline_result = analyze_user_speech(str(audio_path))
    else:
        input_type = detect_text_input_type(args.text)
        pipeline_result = analyze_user_text_or_link(args.text)

    report = generate_demo_report(pipeline_result)
    flex_content = build_risk_report_flex(report)

    print("=== report ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    LINE_DEMO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_paths = build_output_paths(input_type)
    save_json(output_paths["latest_pipeline"], pipeline_result)
    save_json(output_paths["latest_report"], report)
    save_json(output_paths["latest_flex"], flex_content)
    save_json(output_paths["history_pipeline"], pipeline_result)
    save_json(output_paths["history_report"], report)
    save_json(output_paths["history_flex"], flex_content)

    print(f"已將 latest pipeline result 存至：{output_paths['latest_pipeline']}")
    print(f"已將 latest report 存至：{output_paths['latest_report']}")
    print(f"已將 latest flex card 存至：{output_paths['latest_flex']}")
    print()
    print(f"已將歷史 pipeline result 存至：{output_paths['history_pipeline']}")
    print(f"已將歷史 report 存至：{output_paths['history_report']}")
    print(f"已將歷史 flex card 存至：{output_paths['history_flex']}")


if __name__ == "__main__":
    main()
