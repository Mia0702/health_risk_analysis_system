import argparse

from src.output_handler import save_text_json, save_text_result
from src.result_formatter import build_text_result_payload
from src.text_analysis_service import _generate_output_stem
from src.text_cleaner import clean_user_text
from src.text_validator import validate_text_input


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Text Tool: clean direct user text and export txt/json."
    )
    parser.add_argument("--text", required=True, help="Direct user text input.")
    args = parser.parse_args()

    try:
        print("正在驗證文字輸入...")
        validation_metadata = validate_text_input(args.text)

        print("正在清理文字...")
        cleaned_text = clean_user_text(validation_metadata["stripped_text"])

        output_stem = _generate_output_stem()
        result_text_file = save_text_result(output_stem, cleaned_text)

        payload = build_text_result_payload(
            validation_metadata=validation_metadata,
            cleaned_text=cleaned_text,
            result_text_file=result_text_file,
            result_json_file=None,
        )
        result_json_file = save_text_json(output_stem, payload)
        payload["outputs"]["result_json_file"] = result_json_file
        save_text_json(output_stem, payload)

        print("處理完成")
        print(f"清理後字元數: {payload['content']['cleaned_character_count']}")
        print(f"txt 輸出位置: {result_text_file}")
        print(f"json 輸出位置: {result_json_file}")
        return 0
    except (TypeError, ValueError) as error:
        print(f"處理失敗: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
