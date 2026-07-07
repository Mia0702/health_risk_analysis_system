from src.text_analysis_service import analyze_text


def analyze_text_tool(text: str) -> dict:
    """整理使用者直接輸入的純文字成標準化 payload。

    此工具負責將使用者直接輸入的純文字整理成標準化 payload，
    供後續 semantic_extraction 模組使用。

    後續最常使用的欄位是：
    result["content"]["text"]
    """
    return analyze_text(text, save_outputs=True)
