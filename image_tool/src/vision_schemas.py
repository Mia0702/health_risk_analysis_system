from pydantic import BaseModel, Field
from typing import Literal

QualityIssue = Literal[
    "glare",        # 反光
    "blurry",       # 模糊
    "too_dark",     # 太暗
    "cropped",      # 內容被截斷/沒拍全
    "none",         # 沒有問題
]

# RA-3 Section 3：Image Domain Gate 需要的場景分類——沿用既有的單次 Vision
# 呼叫（見 openai_vision_engine.py），不新增第二次 API call。這是通用的
# 四態分類，不含任何特定產品／品牌名稱。
VisualDomain = Literal[
    "supplement_or_food",          # 保健食品／食品包裝或相關標示
    "general_non_health_product",  # 可辨識的一般商品，但不是食品/保健食品
    "clearly_non_product",         # 不是任何商品包裝（人像/風景/美甲/純文件等）
    "uncertain",                   # 無法判斷
]


class VisionOcrResult(BaseModel):
    text: str = Field(description="圖片中可辨識的文字，若完全無法辨識則為空字串")
    is_readable: bool = Field(description="整體而言，這張圖片是否清晰到足以進行後續分析")
    quality_issue: QualityIssue = Field(description="主要品質問題，若無問題請填 none")
    quality_note: str | None = Field(
        default=None,
        description="簡短說明品質問題，例如「包裝右下角反光導致成分表無法辨識」，若無問題請填 null",
    )
    visual_domain: VisualDomain = Field(
        description=(
            "這張圖片整體看起來屬於哪一類：supplement_or_food（保健食品／食品包裝、"
            "營養標示、成分表、食用方法等相關標示）、general_non_health_product"
            "（可以辨識出是某種商品，但明顯不是食品或保健食品，例如家具、3C、日用品）、"
            "clearly_non_product（不是任何商品包裝，例如人像、風景、美甲、純文字文件）、"
            "或 uncertain（無法判斷）。即使圖片沒有可辨識文字，也請依畫面內容盡量判斷。"
        )
    )
    visual_domain_reason: str | None = Field(
        default=None,
        description="簡短說明為什麼判斷成這個 visual_domain，例如「包裝上有營養標示與成分表」或「畫面是家具照片，沒有食品/保健食品相關標示」，找不到明確依據請填 null",
    )