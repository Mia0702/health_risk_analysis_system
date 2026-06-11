"""OCR Tool entry point.

此模組負責啟動整體流程，包含：
- 圖片來源輸入
- 依序呼叫讀取、前處理、OCR 及輸出模組
- 將結果顯示於終端機
"""

import argparse
import sys
from pathlib import Path

from config.settings import OCR_ENGINE, SUPPORTED_ENGINES, SUPPORTED_IMAGE_EXTENSIONS
from src.batch_evaluator import compare_all_for_image, evaluate_folder
from src.image_loader import load_image
from src.image_analysis_service import analyze_image
from src.openai_vision_batch_evaluator import evaluate_openai_vision_folder
from src.output_handler import print_text


def parse_args():
    parser = argparse.ArgumentParser(
        description="簡易 OCR Tool：讀取圖片並將辨識結果儲存成文字檔。"
    )
    parser.add_argument(
        "image_path",
        nargs="?",
        help="輸入圖片檔案路徑或資料夾路徑，支援 png/jpg/jpeg/webp。",
    )
    parser.add_argument(
        "--mode",
        choices=["none", "upscale", "light", "strong"],
        default="none",
        help="選擇前處理模式：none/upscale/light/strong。",
    )
    parser.add_argument(
        "--compare-all",
        action="store_true",
        help="自動執行四種前處理模式比較。",
    )
    parser.add_argument(
        "--auto-select",
        action="store_true",
        help="執行四種模式並自動選出最佳 OCR 結果。",
    )
    parser.add_argument(
        "--evaluate-folder",
        action="store_true",
        help="針對資料夾中的圖片進行批次評估並自動選最佳結果。",
    )
    parser.add_argument(
        "--engine",
        choices=SUPPORTED_ENGINES,
        default=OCR_ENGINE,
        help="選擇 OCR 引擎：easyocr 或 openai_vision。",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    image_path = args.image_path
    mode = args.mode
    compare_all = args.compare_all
    auto_select = args.auto_select
    evaluate_folder_flag = args.evaluate_folder
    engine = args.engine

    if not image_path:
        image_path = input("請輸入圖片檔案路徑或資料夾路徑：").strip()

    try:
        if evaluate_folder_flag:
            if engine == "openai_vision":
                if compare_all or auto_select:
                    print("OpenAI Vision 批次分析不使用 EasyOCR 的 auto-select，將忽略 --auto-select。")
                if mode != "none":
                    print("OpenAI Vision 批次分析不使用 EasyOCR 的前處理模式，將忽略 --mode。")

                folder = Path(image_path)
                image_paths = sorted(
                    [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS]
                )
                total_images = len(image_paths)

                print("=" * 40)
                print("開始進行 OpenAI Vision 批次分析")
                print(f"資料夾：{image_path}")
                print(f"共找到 {total_images} 張圖片")
                print("=" * 40)

                result = evaluate_openai_vision_folder(image_path)

                for index, record in enumerate(result["results"], start=1):
                    print(f"\n[{index}/{total_images}] 分析圖片：{record['image_name']}")
                    if record["status"] == "success":
                        print("分析完成，結果已輸出。")
                    else:
                        print(f"分析失敗：{record['error_message']}")

                print("\n" + "=" * 40)
                print("OpenAI Vision 批次分析完成")
                print(f"成功：{result['successful_images']} 張")
                print(f"失敗：{result['failed_images']} 張")

                print("\n已產生：")
                print(f"- {result['report_csv_path']}")
                print(f"- {result['report_md_path']}")
                print(f"- {result['report_json_path']}")
                print("=" * 40)
                return

            if mode != "none":
                print("偵測到 --evaluate-folder，將忽略 --mode 單一模式設定，批次評估會自動執行四種模式。")
            if compare_all:
                print("偵測到 --evaluate-folder，將以資料夾批次評估流程執行，不需另外指定 --compare-all。")
            if auto_select:
                print("偵測到 --evaluate-folder，將以資料夾批次評估流程執行，不需另外指定 --auto-select。")

            print("=" * 40)
            print("開始進行 OCR 批次評估")
            print(f"資料夾：{image_path}")
            print("=" * 40)

            result = evaluate_folder(image_path)
            print(f"\n批次評估完成")
            print(f"成功：{result['processed_images']} 張")
            print(f"失敗：{result['failed_images']} 張")
            print("\n已產生：")
            print(f"- {result['report_csv_path']}")
            print(f"- {result['report_md_path']}")
            if result.get("error_path"):
                print(f"- {result['error_path']}")
            print("=" * 40)
            return

        print("正在讀取圖片...")
        valid_image_path = load_image(image_path)

        if engine == "openai_vision":
            if compare_all or auto_select:
                print("openai_vision 引擎目前不使用 EasyOCR 的多模式前處理與自動最佳選擇，將直接執行 OpenAI Vision 分析。")
            if mode != "none":
                print("openai_vision 引擎目前不使用 --mode 參數，將直接執行 OpenAI Vision 單張分析。")

            result = analyze_image(image_path, engine="openai_vision", save_outputs=True)
            if result.get("status") == "failed":
                raise RuntimeError(result.get("error_message", "OpenAI Vision analysis failed."))

            print_text(result["ocr_result"]["text"])
            print(f"\n已儲存辨識結果：{result['outputs']['result_text_file']}")
            print(f"已儲存 JSON 結果：{result['outputs']['result_json_file']}")
            return

        should_compare = compare_all or auto_select
        if should_compare:
            if compare_all:
                if mode != "none":
                    print("偵測到 --compare-all，將忽略 --mode 參數並執行全部模式比較。")

                print("=" * 40)
                print("開始批次比較 OCR 前處理模式")
                print(f"輸入圖片：{image_path}")
                print("=" * 40)

                compare_result = compare_all_for_image(valid_image_path)
                for i, mode_result in enumerate(compare_result["mode_results"], 1):
                    print(f"\n[{i}/4] 模式：{mode_result['mode']}")
                    print_text(mode_result["text"])
                    print(f"辨識完成，結果已儲存：{mode_result['output_path']}")

                print(f"\n比較摘要已儲存：{compare_result['comparison_summary_path']}")
                print(f"最佳結果檔案：{compare_result['best_result_path']}")
                print(f"最佳摘要檔案：{compare_result['best_summary_path']}")
                print(f"最佳 JSON 檔案：{compare_result.get('best_json_path')}")
                print("=" * 40)
                print("四種模式比較完成")
                print("請前往 outputs/ 查看辨識結果")
                print("=" * 40)
            else:
                if mode != "none":
                    print("偵測到 --auto-select，將忽略 --mode 參數並執行四種模式比較。")

                print("=" * 40)
                print("開始自動選擇最佳 OCR 模式")
                print(f"輸入圖片：{image_path}")
                print("=" * 40)

                result = analyze_image(
                    image_path,
                    engine="easyocr",
                    auto_select=True,
                    save_outputs=True,
                )
                if result.get("status") == "failed":
                    raise RuntimeError(result.get("error_message", "EasyOCR auto-select analysis failed."))

                print_text(result["ocr_result"]["text"])
                print(f"\n已儲存最佳結果：{result['outputs']['best_text_file']}")
                print(f"已儲存最佳摘要：{result['outputs']['best_summary_file']}")
                print(f"已儲存 JSON 結果：{result['outputs']['best_json_file']}")
                print("=" * 40)
                print("自動選擇最佳 OCR 模式完成")
                print("請前往 outputs/ 查看辨識結果")
            
        else:
            if mode == "none":
                print("未啟用圖片前處理，將直接以原圖進行 OCR。")
            else:
                print(f"已啟用圖片前處理模式：{mode}")

            result = analyze_image(image_path, engine="easyocr", mode=mode, save_outputs=True)
            if result.get("status") == "failed":
                raise RuntimeError(result.get("error_message", "EasyOCR analysis failed."))

            print_text(result["ocr_result"]["text"])
            print(f"\n已儲存辨識結果：{result['outputs']['text_file']}")
            print(f"已儲存 JSON 結果：{result['outputs']['json_file']}")

    except Exception as error:
        print(f"發生錯誤：{error}")
        sys.exit(1)


if __name__ == "__main__":
    main()
