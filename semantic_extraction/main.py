import argparse
import json
from pathlib import Path
import sys

from extraction.semantic_extraction_service import extract_semantic_information


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run semantic extraction on text.")
    input_group = parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument("--text", help="Raw text to extract.")
    input_group.add_argument("--text-file", help="Path to a UTF-8 text file.")
    parser.add_argument("--source-tool", default="unknown")
    parser.add_argument("--source-type", default="text")
    parser.add_argument("--output-stem", default=None)
    parser.add_argument("--no-save", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    try:
        if args.text_file:
            text = Path(args.text_file).read_text(encoding="utf-8")
        else:
            text = args.text

        result = extract_semantic_information(
            text=text,
            source_tool=args.source_tool,
            source_type=args.source_type,
            save_output=not args.no_save,
            output_stem=args.output_stem,
        )
    except Exception as exc:
        print(f"semantic extraction failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
