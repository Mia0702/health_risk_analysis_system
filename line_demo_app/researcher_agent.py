from pathlib import Path
import importlib.util
import os
import sys

from dotenv import load_dotenv

try:
    from .app_config import (
        ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        KNOWLEDGE_ADAPTER,
    )
    from .input_router import detect_text_input_type
except ImportError:
    from app_config import (
        ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        KNOWLEDGE_ADAPTER,
    )
    from input_router import detect_text_input_type

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
RESEARCH_PIPELINE_DIR = PROJECT_ROOT / "research_pipeline"
RESEARCH_PIPELINE_SRC_DIR = RESEARCH_PIPELINE_DIR / "src"


def _load_research_pipeline_service():
    original_sys_path = sys.path.copy()
    original_cwd = Path.cwd()
    try:
        os.chdir(RESEARCH_PIPELINE_DIR)
        sys.path = [
            p
            for p in sys.path
            if p
            and Path(p).resolve() not in {
                BASE_DIR.resolve(),
                PROJECT_ROOT.resolve(),
            }
        ]

        for target in [str(RESEARCH_PIPELINE_SRC_DIR), str(RESEARCH_PIPELINE_DIR)]:
            if target not in sys.path:
                sys.path.insert(0, target)

        for module_name in list(sys.modules):
            if (
                module_name == "src"
                or module_name.startswith("src.")
                or module_name == "config"
                or module_name.startswith("config.")
            ):
                del sys.modules[module_name]

        service_path = RESEARCH_PIPELINE_SRC_DIR / "research_pipeline_service.py"
        spec = importlib.util.spec_from_file_location(
            "research_pipeline_service", service_path
        )
        module = importlib.util.module_from_spec(spec)
        loader = spec.loader
        assert loader is not None
        loader.exec_module(module)
        return module.run_research_pipeline
    finally:
        os.chdir(original_cwd)
        sys.path = original_sys_path


run_research_pipeline = _load_research_pipeline_service()


def _run_pipeline(**kwargs) -> dict:
    original_cwd = Path.cwd()
    try:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        load_dotenv(RESEARCH_PIPELINE_DIR / ".env", override=True)
        os.chdir(RESEARCH_PIPELINE_DIR)
        return run_research_pipeline(**kwargs)
    finally:
        os.chdir(original_cwd)


def analyze_user_text_or_link(user_input: str) -> dict:
    input_type = detect_text_input_type(user_input)
    if input_type == "link":
        return _run_pipeline(
            input_type="link",
            url=user_input,
            include_link_images=True,
            include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
            include_claim_detection=ENABLE_CLAIM_DETECTION_BY_DEFAULT,
            knowledge_adapter=KNOWLEDGE_ADAPTER,
            save_outputs=True,
        )

    return _run_pipeline(
        input_type="text",
        text=user_input,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        include_claim_detection=ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )


def analyze_user_image(image_path: str) -> dict:
    return _run_pipeline(
        input_type="image",
        image_path=image_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        include_claim_detection=ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )


def analyze_user_speech(audio_path: str) -> dict:
    return _run_pipeline(
        input_type="speech",
        audio_path=audio_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        include_claim_detection=ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )
