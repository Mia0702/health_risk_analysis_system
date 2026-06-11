"""Image preprocessing module.

負責：
- 讀取圖片並執行不同前處理模式
- 將前處理後圖片儲存到 outputs/preprocessed_images
- 保留未來更進階處理的擴充點
"""

from pathlib import Path
from PIL import Image, ImageEnhance
from config.settings import PREPROCESS_MODES, PREPROCESSED_IMAGE_DIR


def preprocess_image(image_path: str, mode: str) -> str:
    """Preprocess the image based on the chosen mode.

    mode 參數包含：
    - none：保留原始影像，不另存前處理圖片
    - upscale：只放大圖片，適合文字小但圖片本身清楚
    - light：輕微增強對比與銳利度，保留彩色
    - strong：灰階化並強化對比與銳利度
    """
    if mode not in PREPROCESS_MODES:
        raise ValueError(
            f"未知前處理模式：{mode}。可用模式：{', '.join(PREPROCESS_MODES.keys())}"
        )

    if mode == "none":
        return image_path

    settings = PREPROCESS_MODES[mode]
    source_path = Path(image_path)
    image = Image.open(source_path)

    if settings["grayscale"]:
        image = image.convert("L")
    else:
        image = image.convert("RGB")

    if settings["contrast"] != 1.0:
        contrast = ImageEnhance.Contrast(image)
        image = contrast.enhance(settings["contrast"])

    if settings["sharpness"] != 1.0:
        sharpener = ImageEnhance.Sharpness(image)
        image = sharpener.enhance(settings["sharpness"])

    if settings["scale"] != 1:
        new_size = (image.width * settings["scale"], image.height * settings["scale"])
        image = image.resize(new_size, Image.LANCZOS)

    PREPROCESSED_IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    output_path = PREPROCESSED_IMAGE_DIR / f"{source_path.stem}_{mode}{source_path.suffix}"
    image.save(output_path)

    return str(output_path)
