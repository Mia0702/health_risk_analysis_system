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

除了文字之外，請同時評估這張圖片本身的可讀性：
- 如果因為反光、模糊、過暗、內容被截斷等原因，導致關鍵資訊（如成分、品牌、警語）無法清楚辨識，
  請將 is_readable 設為 false，並在 quality_issue 填入主要原因，quality_note 簡短說明。
- 即使只有部分內容看不清楚，只要會影響後續分析判斷，也請如實標示。
- 如果圖片整體清晰、文字可正常判讀，is_readable 請填 true，quality_issue 填 none。

另外，請依照整張畫面內容（不只是文字），判斷這張圖片屬於以下哪一種
visual_domain：
- supplement_or_food：畫面是保健食品／食品的包裝、營養標示、成分表、
  食用方法、過敏原標示等相關內容。
- general_non_health_product：畫面可以辨識出是某種商品（有品牌／型號／
  商品名稱等），但明顯不是食品或保健食品，例如家具、3C 產品、日用品、
  服飾等。
- clearly_non_product：畫面不是任何商品包裝，例如人像、風景、美甲、
  寵物、純文字文件、截圖等。
- uncertain：畫面內容無法明確判斷屬於以上哪一種。
即使這張圖片完全沒有可辨識的文字，也請依畫面內容盡量給出 visual_domain
判斷，不要只因為沒有文字就一律填 uncertain；並在 visual_domain_reason
簡短說明判斷依據。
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
