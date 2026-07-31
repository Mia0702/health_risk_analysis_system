import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

# 與 main.py 相同：Windows 主控台常用 cp950 編碼，OCR/GPT 內容可能包含 Big5 沒有的字元，
# 印出 Debug Log 時會丟出 UnicodeEncodeError（是 ValueError 子類別，會被誤判成輸入驗證失敗）。
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from app_config import LINE_DEMO_OUTPUT_DIR
from input_router import detect_text_input_type
from intent_classifier import classify_intent
from researcher_agent import (
    analyze_user_image,
    analyze_user_speech,
    analyze_user_text_or_link,
)
from report_agent import (
    generate_demo_report,
    generate_product_query_report,
    generate_registration_report,
    generate_ingredient_report,
    generate_interaction_report,
    is_pipeline_failed,
    build_failure_notice,
)
from templates import (
    build_risk_report_flex,
    build_product_query_flex,
    build_registration_flex,
    build_ingredient_flex,
    build_interaction_flex,
)

REPORT_BUILDERS = {
    "product_query": (generate_product_query_report, build_product_query_flex),
    "health_food_query": (generate_product_query_report, build_product_query_flex),
    "registration_query": (generate_registration_report, build_registration_flex),
    "ingredient_query": (generate_ingredient_report, build_ingredient_flex),
    "effect_query": (generate_ingredient_report, build_ingredient_flex),
    "interaction_query": (generate_interaction_report, build_interaction_flex),
    "claim_analysis_query": (generate_demo_report, build_risk_report_flex),
    # 與 main.py 保持一致：詢問用法用量時回覆成分／功效卡，詢問安全性時沿用風險分析卡。
    "usage_query": (generate_ingredient_report, build_ingredient_flex),
    "safety_query": (generate_demo_report, build_risk_report_flex),
    "general_knowledge_query": (generate_ingredient_report, build_ingredient_flex),
    "general": (generate_demo_report, build_risk_report_flex),
}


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
        description="Run a local LINE demo analysis for text, image, or audio input."
    )
    parser.add_argument("--text", help="Text or URL to analyze")
    parser.add_argument("--image", help="Image file path to analyze")
    parser.add_argument("--audio", help="Audio file path to analyze")
    args = parser.parse_args()

    provided_inputs = [value for value in [args.text, args.image, args.audio] if value]
    if len(provided_inputs) != 1:
        parser.print_help()
        raise SystemExit("\nProvide exactly one of --text, --image, or --audio.")

    intent = "general"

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
        # 只有純文字才判斷意圖，網址(link)一律走預設的風險分析流程
        if input_type == "text":
            intent = classify_intent(args.text)
        pipeline_result = analyze_user_text_or_link(args.text)

    print(f"=== detected intent: {intent} ===")

    LINE_DEMO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_paths = build_output_paths(input_type)

    if is_pipeline_failed(pipeline_result):
        # 分析流程本身已經失敗（例如 OCR 辨識失敗、語音無法辨識），
        # 直接印出給使用者看的中文引導訊息，不要硬產生一堆 Unknown 的報告（需求規格書第 6 點）。
        failure_notice = build_failure_notice(pipeline_result)
        print("=== pipeline failed，給使用者的訊息 ===")
        print(failure_notice)

        save_json(output_paths["latest_pipeline"], pipeline_result)
        save_json(output_paths["history_pipeline"], pipeline_result)
        print(f"Saved latest pipeline result: {output_paths['latest_pipeline']}")
        print(f"Saved history pipeline result: {output_paths['history_pipeline']}")
        return

    report_fn, flex_fn = REPORT_BUILDERS.get(intent, REPORT_BUILDERS["general"])
    report = report_fn(pipeline_result)
    flex_content = flex_fn(report)

    print("=== report ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    save_json(output_paths["latest_pipeline"], pipeline_result)
    save_json(output_paths["latest_report"], report)
    save_json(output_paths["latest_flex"], flex_content)
    save_json(output_paths["history_pipeline"], pipeline_result)
    save_json(output_paths["history_report"], report)
    save_json(output_paths["history_flex"], flex_content)

    print(f"Saved latest pipeline result: {output_paths['latest_pipeline']}")
    print(f"Saved latest report: {output_paths['latest_report']}")
    print(f"Saved latest flex card: {output_paths['latest_flex']}")
    print()
    print(f"Saved history pipeline result: {output_paths['history_pipeline']}")
    print(f"Saved history report: {output_paths['history_report']}")
    print(f"Saved history flex card: {output_paths['history_flex']}")


if __name__ == "__main__":
    main()