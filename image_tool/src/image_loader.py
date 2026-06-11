"""Image loading module.

負責：
- 檢查圖片路徑是否存在
- 驗證副檔名是否受支援
- 回傳可供 OCR 使用的圖片路徑
"""

from pathlib import Path
from config.settings import SUPPORTED_IMAGE_EXTENSIONS


def load_image(image_path: str) -> str:
    """Validate the image path and return the path for OCR usage."""
    if not image_path:
        raise ValueError("請提供圖片路徑。")

    image_file = Path(image_path)
    if not image_file.exists():
        raise FileNotFoundError(f"圖片檔案不存在：{image_path}")
    if not image_file.is_file():
        raise ValueError(f"指定路徑不是檔案：{image_path}")

    if image_file.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        raise ValueError(
            f"不支援的圖片格式：{image_file.suffix}. 支援格式：{', '.join(SUPPORTED_IMAGE_EXTENSIONS)}"
        )

    return str(image_file)
