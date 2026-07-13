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

LINE_DEMO_INPUT_DIR = BASE_DIR / "inputs"
LINE_DEMO_OUTPUT_DIR = BASE_DIR / "outputs"

LINE_DEMO_INPUT_DIR.mkdir(parents=True, exist_ok=True)
LINE_DEMO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

ENABLE_LINK_IMAGES_BY_DEFAULT = True
ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT = (
    os.getenv("ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT", "true").lower() == "true"
)
ENABLE_CLAIM_DETECTION_BY_DEFAULT = (
    os.getenv("ENABLE_CLAIM_DETECTION_BY_DEFAULT", "true").lower() == "true"
)
KNOWLEDGE_ADAPTER = os.getenv("KNOWLEDGE_ADAPTER", "local_csv")

MULTI_MESSAGE_MODE_ENABLED = (
    os.getenv("MULTI_MESSAGE_MODE_ENABLED", "true").lower() == "true"
)
AUTO_ANALYZE_TEXT_ONLY = (
    os.getenv("AUTO_ANALYZE_TEXT_ONLY", "false").lower() == "true"
)
