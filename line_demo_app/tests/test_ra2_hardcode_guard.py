"""RA-2 Section 22 — 靜態 hardcode guard。

掃描本輪（Release Acceptance Fix RA-2）實際修改過的 production 檔案，
確保沒有為了讓驗收案例通過，而寫死比對特定產品／品牌名稱的分支（例如
`if product_name == "台糖精選魚油膠囊": ...`）。用 ast 直接解析程式碼結構、
只檢查真正的執行期字串比較（Eq／In／NotIn 的 Compare 節點），不會被
docstring／註解裡大量出現的「魚油」「紅麴」「台糖」等說明性文字誤判
（那些是既有的真實 LINE 案例說明，ast 完全不會看到 comment 與 docstring
文字內容本身是不是被拿來比較）。
"""

import ast
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent

# 只掃描 RA-2／RA-2 Completion Pass／RA-3 實際有程式碼異動的 production
# 檔案，不含測試檔本身。路徑相對 REPO_ROOT。
RA2_MODIFIED_FILES = [
    BASE_DIR / "main.py",
    BASE_DIR / "multimodal_merge.py",
    BASE_DIR / "report_agent.py",
    BASE_DIR / "templates.py",
    BASE_DIR / "researcher_agent.py",
    BASE_DIR / "pending_multimodal_bundle.py",
    REPO_ROOT / "knowledge_retrieval" / "src" / "query_builder.py",
    REPO_ROOT / "knowledge_retrieval" / "src" / "interaction_context_classifier.py",
    REPO_ROOT / "research_pipeline" / "src" / "image_bridge.py",
    REPO_ROOT / "research_pipeline" / "src" / "research_pipeline_service.py",
    REPO_ROOT / "image_tool" / "src" / "vision_schemas.py",
    REPO_ROOT / "image_tool" / "src" / "openai_vision_engine.py",
    REPO_ROOT / "image_tool" / "src" / "image_analysis_service.py",
    REPO_ROOT / "image_tool" / "src" / "result_formatter.py",
]

FORBIDDEN_HARDCODE_TERMS = [
    "台糖", "威望", "若元", "三得利", "Simply", "三多", "大研生醫", "魚油", "紅麴",
    "IKEA", "ADILS",
]


def _iter_string_constants(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            yield from _iter_string_constants(element)


def _find_hardcoded_comparisons(tree: ast.AST, file_name: str) -> list[str]:
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        for operator, comparator in zip(node.ops, node.comparators):
            if not isinstance(operator, (ast.Eq, ast.In, ast.NotIn)):
                continue
            for value in _iter_string_constants(comparator):
                if value in FORBIDDEN_HARDCODE_TERMS:
                    violations.append(
                        f"{file_name}:{getattr(node, 'lineno', '?')} — 疑似硬編碼比對 {value!r}"
                    )
    return violations


def test_ra2_modified_files_do_not_hardcode_specific_product_names():
    all_violations: list[str] = []
    for path in RA2_MODIFIED_FILES:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        all_violations.extend(_find_hardcoded_comparisons(tree, path.name))
    assert all_violations == [], "\n".join(all_violations)
