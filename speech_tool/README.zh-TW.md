# Speech Tool

Speech Tool 會將音訊檔轉成文字，並回傳整理後 transcript，供後續 Semantic Extraction 使用。

本系統僅供學術展示與初步風險篩選使用，不構成醫療建議。查無資料不代表產品或宣稱一定安全；查到產品資料也不代表該產品適合所有使用者。

## 職責

- 驗證本地音訊檔。
- 透過設定的 speech-to-text 引擎轉錄音訊。
- 清理 transcript 文字。
- 回傳 transcript JSON payload。
- 可選擇儲存 transcript 輸出。

## 環境變數

OpenAI 轉錄需要：

```text
OPENAI_API_KEY=your_openai_api_key_here
```

## CLI

```powershell
python main.py --audio "inputs/sample.m4a"
```

## Python 使用

```python
from src.speech_analysis_service import analyze_speech

result = analyze_speech("inputs/sample.m4a")
print(result["transcript"]["text"])
```

## Agent Tool

```python
from tools.speech_analysis_tool import analyze_speech_tool

result = analyze_speech_tool("inputs/sample.m4a")
```

## 支援格式

支援格式依引擎而定，常見格式包含 `mp3`、`mp4`、`mpeg`、`mpga`、`m4a`、`wav`、`webm`、`ogg`、`flac`。

## 輸出

產生的 transcript 檔案位於 `outputs/`，不應提交。
