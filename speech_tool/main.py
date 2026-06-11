import argparse
import sys

from src.audio_validator import validate_audio_file
from src.speech_analysis_service import analyze_speech


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe a local audio file.")
    parser.add_argument("--audio", required=True, help="Path to a local audio file.")
    args = parser.parse_args()

    try:
        print("正在驗證音訊檔...")
        validate_audio_file(args.audio)
        print("正在進行語音轉文字...")
        result = analyze_speech(args.audio, save_outputs=True)

        if result.get("status") == "failed":
            error = result.get("error", {})
            print(f"轉錄失敗：{error.get('message', 'Unknown error')}", file=sys.stderr)
            return 1

        print("轉錄完成")
        print(f"transcript 字元數：{result['transcript']['recognized_characters']}")
        print(f"txt 輸出位置：{result['outputs']['result_text_file']}")
        print(f"json 輸出位置：{result['outputs']['result_json_file']}")
        return 0
    except (FileNotFoundError, ValueError) as exc:
        print(f"音訊檔驗證失敗：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"執行失敗：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
