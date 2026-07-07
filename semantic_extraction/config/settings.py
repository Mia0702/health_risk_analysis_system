from pathlib import Path

from dotenv import load_dotenv


CURRENT_FILE = Path(__file__).resolve()
MODULE_ROOT = CURRENT_FILE.parents[1]
PROJECT_ROOT = CURRENT_FILE.parents[2]

BASE_DIR = MODULE_ROOT
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"
DEFAULT_EXTRACTION_STRATEGY = "semantic_extraction"

# GPT-5.4 mini supports the Responses API and Structured Outputs.
OPENAI_MODEL = "gpt-5.4-mini"

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(MODULE_ROOT / ".env", override=False)
