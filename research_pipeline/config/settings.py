from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
WORKSPACE_DIR = BASE_DIR.parent

TEXT_TOOL_DIR = WORKSPACE_DIR / "text_tool"
IMAGE_TOOL_DIR = WORKSPACE_DIR / "image_tool"
SPEECH_TOOL_DIR = WORKSPACE_DIR / "speech_tool"
LINK_TOOL_DIR = WORKSPACE_DIR / "link_tool"
SEMANTIC_EXTRACTION_DIR = WORKSPACE_DIR / "semantic_extraction"
KNOWLEDGE_RETRIEVAL_DIR = WORKSPACE_DIR / "knowledge_retrieval"

DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"

SUPPORTED_INPUT_TYPES = [
    "text",
    "image",
    "speech",
    "link",
]

DEFAULT_IMAGE_ENGINE = "openai_vision"
ENABLE_LINK_EMBEDDED_IMAGE_ANALYSIS_BY_DEFAULT = False
MAX_LINK_CANDIDATE_IMAGES = 3
MAX_LINK_IMAGE_ATTEMPTS = 8
MAX_SUCCESSFUL_LINK_IMAGE_ANALYSES = 3
MIN_LINK_IMAGE_CANDIDATE_SCORE = 0.5
LOW_VALUE_IMAGE_TEXT_PATTERNS = [
    "image does not contain readable text",
    "no useful OCR text",
    "decorative image",
    "low information image",
]
LINK_IMAGE_DOWNLOAD_TIMEOUT = 20
LINK_IMAGE_DOWNLOAD_DIR = DEFAULT_OUTPUT_DIR / "downloaded_link_images"
SUPPORTED_DOWNLOADED_IMAGE_CONTENT_TYPES = [
    "image/jpeg",
    "image/png",
    "image/webp",
]
DEFAULT_LINK_IMAGE_ENGINE = "openai_vision"
