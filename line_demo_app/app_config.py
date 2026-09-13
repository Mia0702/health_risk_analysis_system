from pathlib import Path
from dotenv import load_dotenv
import os

CURRENT_FILE = Path(__file__).resolve()
BASE_DIR = CURRENT_FILE.parent
PROJECT_ROOT = BASE_DIR.parent

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(BASE_DIR / ".env", override=False)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
LINE_CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
LINE_CHANNEL_SECRET = os.getenv("LINE_CHANNEL_SECRET")


def _positive_int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


IMAGE_COLLECTION_REMINDER_SECONDS = _positive_int_env("IMAGE_COLLECTION_REMINDER_SECONDS", 20)
IMAGE_COLLECTION_EXPIRE_SECONDS = _positive_int_env("IMAGE_COLLECTION_EXPIRE_SECONDS", 60)

# 只能顯示「已設定／未設定」狀態，絕對不可以印出金鑰／權杖本身的明碼內容，
# 否則會外洩到主控台或任何收集 stdout 的 log 系統。
print("OPENAI_API_KEY =", "已設定" if OPENAI_API_KEY else "未設定")
print("LINE_CHANNEL_ACCESS_TOKEN =", "已設定" if LINE_CHANNEL_ACCESS_TOKEN else "未設定")
print("LINE_CHANNEL_SECRET =", "已設定" if LINE_CHANNEL_SECRET else "未設定")

LINE_DEMO_INPUT_DIR = BASE_DIR / "inputs"
LINE_DEMO_OUTPUT_DIR = BASE_DIR / "outputs"

LINE_DEMO_INPUT_DIR.mkdir(parents=True, exist_ok=True)
LINE_DEMO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

ENABLE_LINK_IMAGES_BY_DEFAULT = True
ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT = True
