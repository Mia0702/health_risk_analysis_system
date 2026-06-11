RISK_STYLES = {
    "high": {"label": "高風險", "color": "#D93025", "background": "#FCE8E6"},
    "medium": {"label": "中風險", "color": "#F29900", "background": "#FFF4E5"},
    "low": {"label": "低風險", "color": "#188038", "background": "#E6F4EA"},
    "unknown": {"label": "未知", "color": "#5F6368", "background": "#F1F3F4"},
}

INPUT_TYPE_LABELS = {
    "text": "文字",
    "link": "連結",
    "image": "圖片",
    "speech": "語音",
    "unknown": "未知",
}


def _risk_style(risk_level: str) -> dict:
    return RISK_STYLES.get(risk_level, RISK_STYLES["unknown"])


def _input_type_label(input_type: str) -> str:
    return INPUT_TYPE_LABELS.get(input_type, INPUT_TYPE_LABELS["unknown"])


def _limited_items(items: list[str], limit: int, default: str) -> list[str]:
    visible_items = [str(item).strip() for item in items if str(item).strip()][:limit]
    return visible_items or [default]


def _section(title: str, items: list[str], color: str) -> dict:
    contents = [
        {"type": "text", "text": title, "weight": "bold", "size": "sm", "color": "#202124"}
    ]
    for item in items:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "•", "size": "sm", "color": color, "flex": 0},
                    {"type": "text", "text": item, "wrap": True, "size": "sm", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def build_risk_report_flex(report: dict) -> dict:
    risk_level = report.get("risk_level", "unknown")
    style = _risk_style(risk_level)
    summary = report.get("summary", "目前輸入內容不足，無法判斷明確風險。")
    suggestion = report.get(
        "suggestion",
        "建議不要僅依此內容判斷，若涉及疾病治療應諮詢專業醫師。",
    )
    main_claims = _limited_items(
        report.get("main_claims", []),
        3,
        "未偵測到明確宣稱",
    )
    risk_signals = _limited_items(
        report.get("risk_signals", []),
        4,
        "目前未偵測到明顯可疑訊號",
    )
    input_label = _input_type_label(report.get("input_type", "unknown"))

    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "spacing": "sm",
            "backgroundColor": style["color"],
            "contents": [
                {
                    "type": "text",
                    "text": "保健食品風險分析",
                    "weight": "bold",
                    "size": "lg",
                    "color": "#FFFFFF",
                },
                {
                    "type": "text",
                    "text": "AI 初步判讀結果",
                    "size": "xs",
                    "color": "#FFFFFF",
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "spacing": "md",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    "paddingAll": "14px",
                    "cornerRadius": "8px",
                    "backgroundColor": style["background"],
                    "spacing": "sm",
                    "contents": [
                        {
                            "type": "text",
                            "text": f"風險等級：{style['label']}",
                            "weight": "bold",
                            "size": "xl",
                            "color": style["color"],
                        },
                        {
                            "type": "text",
                            "text": f"輸入類型：{input_label}",
                            "size": "xs",
                            "color": "#5F6368",
                        },
                    ],
                },
                {"type": "text", "text": summary, "wrap": True, "size": "sm", "color": "#202124"},
                {"type": "separator", "color": "#E0E0E0"},
                _section("主要宣稱", main_claims, style["color"]),
                {"type": "separator", "color": "#E0E0E0"},
                _section("可疑訊號", risk_signals, style["color"]),
                {"type": "separator", "color": "#E0E0E0"},
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "sm",
                    "contents": [
                        {"type": "text", "text": "建議", "weight": "bold", "size": "sm", "color": "#202124"},
                        {"type": "text", "text": suggestion, "wrap": True, "size": "sm", "color": "#3C4043"},
                    ],
                },
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "backgroundColor": "#F8F9FA",
            "contents": [
                {
                    "type": "text",
                    "text": "此結果為初步分析，不能取代醫師或專業判斷。",
                    "wrap": True,
                    "size": "xs",
                    "color": "#5F6368",
                }
            ],
        },
    }
