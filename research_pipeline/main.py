from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

CURRENT_FILE = Path(__file__).resolve()
MODULE_ROOT = CURRENT_FILE.parent
PROJECT_ROOT = CURRENT_FILE.parent.parent

BASE_DIR = MODULE_ROOT
load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(MODULE_ROOT / ".env", override=False)

from src.pipeline_input_validator import validate_pipeline_input
from src.research_pipeline_service import run_research_pipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Research Pipeline v2 CLI")
    parser.add_argument(
        "--type",
        required=True,
        dest="input_type",
        choices=["text", "image", "speech", "link"],
    )
    parser.add_argument("--text")
    parser.add_argument("--image-path")
    parser.add_argument("--audio-path")
    parser.add_argument("--url")
    parser.add_argument("--include-link-images", action="store_true")
    parser.add_argument("--output-stem")
    parser.add_argument("--no-save", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not os.getenv("OPENAI_API_KEY"):
        print(
            "警告：未找到 OPENAI_API_KEY，涉及 OpenAI API 的工具可能無法執行。"
        )

    normalized = validate_pipeline_input(
        input_type=args.input_type,
        text=args.text,
        image_path=args.image_path,
        audio_path=args.audio_path,
        url=args.url,
    )

    if args.include_link_images and args.input_type != "link":
        print("--include-link-images 僅對 link 輸入有效，已忽略。")

    print(f"Input type: {args.input_type}")

    def print_progress(event: str, detail: str) -> None:
        messages = {
            "tool_started": f"Calling Tool: {detail}",
            "tool_completed": "Tool stage complete",
            "semantic_started": "Running Semantic Extraction for link text" if args.input_type == "link" else "Running Semantic Extraction",
            "semantic_completed": "Semantic Extraction complete",
            "link_images_enabled": "Embedded image analysis enabled",
            "candidate_images_found": detail,
            "candidate_images_considered": detail,
            "embedded_image_download_started": detail,
            "embedded_image_tool_started": detail,
            "embedded_image_skipped": detail,
            "embedded_image_semantic_started": detail,
            "embedded_image_completed": detail,
            "embedded_image_failed": detail,
            "embedded_image_summary": detail,
            "merge_started": detail,
            "merge_completed": detail,
            "output_saved": f"Pipeline JSON: {detail}",
        }
        print(messages.get(event, detail))

    result = run_research_pipeline(
        input_type=args.input_type,
        text=normalized.get("text"),
        image_path=normalized.get("image_path"),
        audio_path=normalized.get("audio_path"),
        url=normalized.get("url"),
        include_link_images=args.include_link_images,
        save_outputs=not args.no_save,
        output_stem=args.output_stem,
        progress_callback=print_progress,
    )

    if result.get("status") != "success":
        error = result.get("error", {})
        print(f"Pipeline failed at {error.get('stage')}: {error.get('message')}")


if __name__ == "__main__":
    main()
