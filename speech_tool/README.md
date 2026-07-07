# Speech Tool

## 模組定位

Speech Tool 負責將語音或音訊檔轉為文字逐字稿。它的輸出是標準化 transcript txt / json，後續可交給 `semantic_extraction` 模組使用。

## 它不做什麼

- 不做 semantic extraction
- 不做資料庫查詢
- 不做知識圖譜
- 不做風險分析
- 不做即時語音串流
- 不做說話者分離
- 不做語音翻譯
- 不摘要 transcript

## 流程

```text
Audio File
↓
Speech Tool
↓
Transcript txt / json
↓
後續可交給 semantic_extraction
```

## 安裝方式

```bash
pip install -r requirements.txt
```

## API Key

可使用 `.env` 或環境變數設定 OpenAI API Key：

```bash
OPENAI_API_KEY=your_api_key_here
```

## CLI 用法

```bash
python main.py --audio "inputs/sample.m4a"
```

成功後會輸出：

- `outputs/<stem>_transcript.txt`
- `outputs/<stem>_transcript.json`

## Python Service 用法

```python
from src.speech_analysis_service import analyze_speech

result = analyze_speech("inputs/sample.m4a")
print(result["transcript"]["text"])
```

## Agent Tool 用法

```python
from tools.speech_analysis_tool import analyze_speech_tool

result = analyze_speech_tool("inputs/sample.m4a")
print(result["transcript"]["text"])
```

## 設定

預設 transcription model：

```python
OPENAI_TRANSCRIPTION_MODEL = "gpt-4o-transcribe"
```

若未來想降低成本，可在 `config/settings.py` 改為：

```python
OPENAI_TRANSCRIPTION_MODEL = "gpt-4o-mini-transcribe"
```

目前 validator 支援：

- `.mp3`
- `.mp4`
- `.mpeg`
- `.mpga`
- `.m4a`
- `.wav`
- `.webm`
- `.ogg`
- `.flac`

OpenAI 官方 Speech to Text 文件目前列出的常見上傳格式為 `mp3`, `mp4`, `mpeg`, `mpga`, `m4a`, `wav`, `webm`，檔案大小限制為 25 MB。本工具額外允許 `.ogg` 與 `.flac`，若 API 端拒絕，會回傳 failed payload。

## 錯誤處理策略

- 明確輸入錯誤，例如路徑不存在、不支援副檔名、超過大小限制：直接 raise `FileNotFoundError` 或 `ValueError`
- API 執行失敗或轉錄結果不可用：回傳 `status: "failed"` payload

## 測試

本地單元測試預設不會呼叫 OpenAI API，主要測 validator、formatter、cleaner 與 output payload 格式。

```bash
pytest
```
