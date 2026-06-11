"""Configuration module.

負責：
- 管理 OCR Tool 的設定參數
- 將來可放置輸入/輸出路徑、OCR 選項等
"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = BASE_DIR / "inputs"
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"
PREPROCESSED_IMAGE_DIR = DEFAULT_OUTPUT_DIR / "preprocessed_images"
DEFAULT_IMAGE_ENGINE = "openai_vision"

OCR_LANGUAGES = ["ch_tra", "en"]
OCR_ENGINE = "easyocr"
SUPPORTED_ENGINES = ["easyocr", "openai_vision"]

OPENAI_VISION_MODEL = "gpt-5.4-mini"
OPENAI_IMAGE_DETAIL = "high"
OPENAI_VISION_PROMPT = """
請精確讀取圖片中可見的文字，盡量保留原始內容與順序。
不要加入圖片中不存在的資訊。
若文字有多行，請以換行區隔。
若圖片包含產品標籤，請優先讀取：
- 產品名稱
- 品牌
- 成分
- 功效宣稱
- 劑量或數量
- 警語
但仍然輸出所有清楚可辨識的文字。
"""

USE_GPU = False
OUTPUT_SUFFIX = "_result"
OUTPUT_EXTENSION = ".txt"
SUPPORTED_IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"]

PREPROCESS_MODES = {
    "none": {
        "scale": 1,
        "grayscale": False,
        "contrast": 1.0,
        "sharpness": 1.0,
    },
    "upscale": {
        "scale": 2,
        "grayscale": False,
        "contrast": 1.0,
        "sharpness": 1.0,
    },
    "light": {
        "scale": 2,
        "grayscale": False,
        "contrast": 1.2,
        "sharpness": 1.1,
    },
    "strong": {
        "scale": 2,
        "grayscale": True,
        "contrast": 1.5,
        "sharpness": 1.5,
    },
}

OCR_SCORE_WEIGHTS = {
    "weighted_confidence": 0.60,
    "average_confidence": 0.20,
    "valid_character_ratio": 0.20,
    "noise_ratio_penalty": 0.10,
}
