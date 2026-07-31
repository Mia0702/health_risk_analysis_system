"""Dynamic imports for sibling projects with colliding package names."""

from __future__ import annotations

import importlib
import sys
from types import ModuleType
from typing import Any

from config.settings import (
    IMAGE_TOOL_DIR,
    KNOWLEDGE_RETRIEVAL_DIR,
    LINK_TOOL_DIR,
    SEMANTIC_EXTRACTION_DIR,
    SPEECH_TOOL_DIR,
    TEXT_TOOL_DIR,
)

PROJECT_DIRS = {
    "text_tool": TEXT_TOOL_DIR,
    "image_tool": IMAGE_TOOL_DIR,
    "speech_tool": SPEECH_TOOL_DIR,
    "link_tool": LINK_TOOL_DIR,
    "semantic_extraction": SEMANTIC_EXTRACTION_DIR,
    "knowledge_retrieval": KNOWLEDGE_RETRIEVAL_DIR,
}

PROJECT_IMPORTS = {
    "text_tool": ("src.text_analysis_service", "analyze_text"),
    "image_tool": ("src.image_analysis_service", "analyze_image"),
    "speech_tool": ("src.speech_analysis_service", "analyze_speech"),
    "link_tool": ("src.link_analysis_service", "analyze_link"),
    "semantic_extraction": (
        "extraction.semantic_extraction_service",
        "extract_semantic_information",
    ),
    "knowledge_retrieval": (
        "src.knowledge_retrieval_service",
        "retrieve_health_interactions",
    ),
}

CONFLICTING_TOP_LEVEL_PACKAGES = ("src", "config", "extraction")


def _project_import_paths(project_dir) -> list[str]:
    paths = [str(project_dir)]
    venv_site_packages = project_dir / "venv" / "Lib" / "site-packages"
    if venv_site_packages.exists():
        paths.append(str(venv_site_packages))
    return paths


def configure_tool_paths() -> None:
    """Validate sibling project directories and add existing paths to sys.path."""
    for project_name, project_dir in PROJECT_DIRS.items():
        if not project_dir.exists():
            raise FileNotFoundError(
                f"Missing sibling project '{project_name}' at: {project_dir}"
            )

        for project_path in _project_import_paths(project_dir):
            if project_path not in sys.path:
                sys.path.append(project_path)


def _clear_conflicting_modules() -> None:
    for module_name in list(sys.modules):
        if module_name in CONFLICTING_TOP_LEVEL_PACKAGES or module_name.startswith(
            tuple(f"{name}." for name in CONFLICTING_TOP_LEVEL_PACKAGES)
        ):
            sys.modules.pop(module_name, None)


def _import_module_from_project(project_name: str) -> ModuleType:
    if project_name not in PROJECT_DIRS:
        raise ValueError(f"Unsupported sibling project: {project_name}")

    project_dir = PROJECT_DIRS[project_name]
    if not project_dir.exists():
        raise FileNotFoundError(
            f"Missing sibling project '{project_name}' at: {project_dir}"
        )

    module_path, _ = PROJECT_IMPORTS[project_name]
    project_paths = _project_import_paths(project_dir)
    original_sys_path = list(sys.path)

    try:
        _clear_conflicting_modules()
        sys.path = [
            *project_paths,
            *[path for path in sys.path if path not in project_paths],
        ]
        return importlib.import_module(module_path)
    finally:
        sys.path = original_sys_path


def load_tool_function(project_name: str) -> Any:
    """Load one service function from a sibling project without permanent src collisions."""
    module = _import_module_from_project(project_name)
    _, function_name = PROJECT_IMPORTS[project_name]

    try:
        return getattr(module, function_name)
    except AttributeError as exc:
        raise ImportError(
            f"Sibling project '{project_name}' does not expose '{function_name}'."
        ) from exc


def load_tool_module(project_name: str) -> ModuleType:
    """Load a sibling project's whole service module (when more than one function is needed).

    用於 product_retrieval_bridge：knowledge_retrieval_service 模組同時提供
    retrieve_health_interactions（交互作用查詢）與 retrieve_product_info（產品資料查詢），
    load_tool_function 只能取單一函式，因此另外提供這個版本回傳整個模組。
    """
    return _import_module_from_project(project_name)
