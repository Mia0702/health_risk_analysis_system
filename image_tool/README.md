# OCR Tool

## 專案目標

建立一個獨立的 Python OCR 圖片分析工具，第一階段專注在圖片文字辨識功能。此版本使用 EasyOCR 進行 OCR，並支援比較不同前處理模式的辨識效果。

## 核心處理流程

1. 圖片輸入
2. 圖片讀取
3. 圖片前處理（可選模式）
4. OCR 辨識
5. 文字整理
6. 輸出結果

## 資料夾與檔案用途

- `main.py`：專案啟動點，負責組合各模組流程，展示結果並啟動輸出。
- `config/`：放置設定檔或預設參數，例如 OCR 選項、輸入/輸出路徑等。
- `src/`：主要功能模組。
  - `image_loader.py`：負責讀取輸入圖片檔案。
  - `image_preprocess.py`：負責不同前處理模式，並將處理後圖片儲存成新檔。
  - `ocr_engine.py`：負責呼叫 EasyOCR 引擎並取得文字結果。
  - `text_processor.py`：負責文字整理、清理、格式化等後處理。
  - `output_handler.py`：負責將辨識結果輸出到終端機與儲存成文字檔。
- `inputs/`：放置測試或範例輸入圖片。
- `outputs/`：存放辨識結果文字檔與結構化 JSON 檔。
- `outputs/preprocessed_images/`：存放前處理後的圖片。
- `tests/`：未來放置單元測試與整合測試。
- `requirements.txt`：列出必要 Python 套件。

## 第一版 MVP 功能範圍

- 接收一張圖片作為輸入
- 讀取圖片
- 選擇四種前處理模式
- 使用 EasyOCR 辨識圖片中的文字
- 將辨識結果顯示在終端機
- 將辨識結果儲存成文字檔

## 安裝依賴套件

```bash
pip install -r requirements.txt
```

> Windows 使用者若 EasyOCR 安裝時遇到 PyTorch 問題，請先依照 PyTorch 官方文件安裝 `torch` 與 `torchvision`，例如：
> ```bash
> pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
> ```

## 執行方式

原圖 OCR：

```bash
python main.py inputs/test.jpg
```

明確指定 none：

```bash
python main.py inputs/test.jpg --mode none
```

只放大：

```bash
python main.py inputs/test.jpg --mode upscale
```

輕度前處理：

```bash
python main.py inputs/test.jpg --mode light
```

強前處理：

```bash
python main.py inputs/test.jpg --mode strong
```

若未提供圖片路徑，程式會提示你手動輸入。

## 前處理模式說明

- `none`
  - 原圖直接 OCR，適合作為基準結果。
- `upscale`
  - 只放大圖片，適合文字偏小但原圖清楚的圖片。
- `light`
  - 輕微提高對比和銳利度，保留彩色，適合一般可讀但辨識稍有誤差的圖片。
- `strong`
  - 灰階化並強化對比與銳利度，適合低對比或背景干擾較多的圖片，但可能造成部分字形變化，未必總是更準。

## 輸出結果位置

文字輸出檔案：
- `outputs/test_result.txt`
- `outputs/test_upscale_result.txt`
- `outputs/test_light_result.txt`
- `outputs/test_strong_result.txt`
- `outputs/test_result.json`

前處理圖片：
- `outputs/preprocessed_images/test_upscale.png`
- `outputs/preprocessed_images/test_light.png`
- `outputs/preprocessed_images/test_strong.png`

## EasyOCR 與未來擴充

本專案目前使用 `EasyOCR` 作為 OCR 引擎，支援繁體中文與英文辨識。EasyOCR 的流程已穩定，適合先完成 image_tool 的功能與後續 API 串接。

## OCR 引擎切換

本工具現在支援兩種 OCR 引擎：

- `easyocr`：本機 OCR，可做多模式前處理比較
- `openai_vision`：雲端 OpenAI Vision 分析，適合複雜圖片與真實拍攝場景

### 使用 EasyOCR
```bash
python main.py inputs/test.jpg --engine easyocr --auto-select
```

### 使用 OpenAI Vision
```bash
python main.py inputs/test.jpg --engine openai_vision
```

OpenAI Vision 目前支援單張圖片分析，且不會使用 EasyOCR 的四種模式比較。

## 服務層 / 程式整合
image_tool 已新增可供其他 Python 模組直接呼叫的 service：

- `src/image_analysis_service.py`
- `analyze_image(image_path, engine="openai_vision", mode="none", auto_select=False, save_outputs=True)`

這個 service 會回傳標準化的結果 payload，並可同時儲存文字與 JSON 檔案。

### 直接呼叫範例
```python
from src.image_analysis_service import analyze_image

payload = analyze_image(
    "inputs/test.jpg",
    engine="openai_vision",
    save_outputs=True,
)
print(payload["ocr_result"]["text"])
```

## Agent Tool
tool 也已新增到 `tools/image_analysis_tool.py`，提供易於 Agent 與外部整合的介面：

```python
from tools.image_analysis_tool import analyze_product_image_tool

payload = analyze_product_image_tool("inputs/test.jpg")
```

## OpenAI Vision 資料夾批次分析

請使用：
```bash
python main.py inputs/evaluation_set --engine openai_vision --evaluate-folder
```

系統會：
- 掃描資料夾內第一層支援的圖片（png/jpg/jpeg/webp）
- 逐張呼叫 OpenAI Vision 分析
- 產生每張圖片的 txt / json
- 產生整體批次報告 csv / md / json

輸出檔案：
- `outputs/<image_name>_openai_vision_result.txt`
- `outputs/<image_name>_openai_vision_result.json`
- `outputs/openai_vision_evaluation_report.csv`
- `outputs/openai_vision_evaluation_report.md`
- `outputs/openai_vision_evaluation_report.json`

注意：
- 此批次分析不使用 EasyOCR 的前處理模式與 auto-select
- 若某張圖片失敗，會記錄錯誤並繼續處理其他圖片

## OpenAI Vision API 設定

請先設定環境變數：

PowerShell 範例：
```powershell
$env:OPENAI_API_KEY="你的 API Key"
```

或在系統環境變數中設定 `OPENAI_API_KEY`。

若未設定 API Key，程式將顯示：

`未找到 OPENAI_API_KEY，無法使用 openai_vision 引擎。`

若未來要切換到其他 OCR 引擎，只要替換 `src/ocr_engine.py` 內的 `extract_text_from_image` 與 `extract_ocr_items_from_image` 實作，其他模組仍可保留現有流程。

## 四種模式自動比較

### 執行指令
```bash
python main.py inputs/test.jpg --compare-all
```

### 會自動產生
- `outputs/test_result.txt`
- `outputs/test_upscale_result.txt`
- `outputs/test_light_result.txt`
- `outputs/test_strong_result.txt`
- `outputs/test_comparison_summary.txt`
- `outputs/test_best_result.txt`
- `outputs/test_best_summary.txt`

### 若有前處理圖片，也會產生
- `outputs/preprocessed_images/test_upscale.png`
- `outputs/preprocessed_images/test_light.png`
- `outputs/preprocessed_images/test_strong.png`

### 說明
- 此功能可用來快速比較不同前處理模式的 OCR 表現
- `--compare-all` 現在會自動選出最佳結果，並額外輸出最優 OCR 檔案與摘要
- 比較摘要中的字元數與品質分數僅供粗略參考，不代表字元數最多就一定最準
- 最終仍建議人工比對哪一份辨識結果最接近原圖

### 自動選擇最佳 OCR 結果
- 指令：`python main.py inputs/test.jpg --compare-all`
- 可接受的 mode 比較仍為：`none`, `upscale`, `light`, `strong`
- 系統會在四種模式比較後，自動選出最佳模式並輸出：
  - `outputs/test_best_result.txt`
  - `outputs/test_best_summary.txt`

### 自動選擇模式是啟發式評分
- 選擇依據為 EasyOCR confidence 及簡單文字品質指標
- 此功能適合快速選出候選結果，但仍建議人工確認
- 若有特殊圖像或文字極少，最好親自比對每個模式的結果

## 多張圖片批次評估

### 1. 準備測試資料夾
請建立一個資料夾，例如：

`inputs/evaluation_set/`

並放入多張待測試的圖片。

### 2. 執行指令
```bash
python main.py inputs/evaluation_set --evaluate-folder
```

### 3. 系統會自動完成
- 每張圖片執行四種前處理模式
- 每種模式 OCR 與品質評分
- 自動選擇最佳模式
- 產生每張圖片 best result
- 產生整體 CSV 與 Markdown 報告

### 4. 產出檔案
- `outputs/evaluation_report.csv`
- `outputs/evaluation_report.md`
- `outputs/evaluation_report.json`
- 若有失敗圖片，可產生 `outputs/evaluation_errors.txt`

### 升級後測試方式
1. 使用先前已有的資料夾測試：
   ```bash
   python main.py inputs/evaluation_set --evaluate-folder
   ```
2. 重新產生 `outputs/evaluation_report.csv`, `outputs/evaluation_report.md`, `outputs/evaluation_report.json`。
3. 與先前 EasyOCR 結果人工比較，觀察目前工具在以下場景的表現：
   - 中文標籤辨識
   - 英文包裝辨識
   - 小字與瓶身拍攝場景辨識

### 5. 人工準確性驗證方式
1. 打開 `outputs/evaluation_report.csv`
2. 人工查看每張圖片的四份 OCR 結果與 best result
3. 在 `human_best_mode` 欄位手動填寫真正最佳模式
4. 在 `match_human_judgment` 欄位填入 `Y` 或 `N`
5. 後續可統計系統自動選擇與人工判斷的一致率

### 6. 注意事項
- 分數是啟發式評估，不代表絕對正確
- 最終仍需透過人工比對確認
- 若某些圖片系統選擇與人工判斷差異大，之後可用來微調評分公式

