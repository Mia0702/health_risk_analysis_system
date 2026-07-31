from pydantic import BaseModel, Field
from typing import Literal

QualityIssue = Literal[
    "glare",        # 反光
    "blurry",       # 模糊
    "too_dark",     # 太暗
    "cropped",      # 內容被截斷/沒拍全
    "none",         # 沒有問題
]


class VisionOcrResult(BaseModel):
    text: str = Field(description="圖片中可辨識的文字，若完全無法辨識則為空字串")
    is_readable: bool = Field(description="整體而言，這張圖片是否清晰到足以進行後續分析")
    quality_issue: QualityIssue = Field(description="主要品質問題，若無問題請填 none")
    quality_note: str | None = Field(
        default=None,
        description="簡短說明品質問題，例如「包裝右下角反光導致成分表無法辨識」，若無問題請填 null",
    )