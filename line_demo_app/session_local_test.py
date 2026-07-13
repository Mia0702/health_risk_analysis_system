from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from line_demo_app.multi_input_orchestrator import analyze_session
from line_demo_app.report_agent import generate_demo_report
from line_demo_app.session_manager import (
    SESSION_INPUT_ROOT,
    add_image_message,
    add_text_message,
    clear_session,
    complete_session,
    create_or_get_session,
    get_session,
    mark_session_processing,
)
from line_demo_app.templates import build_flex_for_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a local multi-message LINE session.")
    parser.add_argument("--image", action="append", default=[], help="Image path; repeat up to five times.")
    parser.add_argument("--text", action="append", default=[], help="Question text; repeat up to three times.")
    parser.add_argument("--user-id", default="local-test-user")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.image and not args.text:
        raise SystemExit("At least one --image or --text is required.")

    clear_session(args.user_id)
    session = create_or_get_session(args.user_id)
    session_dir = SESSION_INPUT_ROOT / session["session_id"]
    session_dir.mkdir(parents=True, exist_ok=True)

    for index, raw_path in enumerate(args.image, start=1):
        source = Path(raw_path).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        destination = session_dir / f"image_{index:03d}{source.suffix.lower() or '.jpg'}"
        shutil.copy2(source, destination)
        add_image_message(args.user_id, f"local-image-{index}", str(destination))
    for text in args.text:
        add_text_message(args.user_id, text)

    session = get_session(args.user_id)
    print(f"建立模擬 session: {session['session_id']}")
    print(f"已收到 {len(session['images'])} 張圖片、{len(session['texts'])} 則文字")

    processing = mark_session_processing(args.user_id)
    pipeline_result = analyze_session(processing)
    report = generate_demo_report(pipeline_result)
    flex = build_flex_for_report(report)
    complete_session(args.user_id)

    intent = (pipeline_result.get("intent_stage") or {}).get("result", {}).get("intent_type")
    print(f"intent_type = {intent}")
    print("\nReport JSON")
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    print("\nFlex Card JSON")
    print(json.dumps(flex, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

