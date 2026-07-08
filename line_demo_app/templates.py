RISK_STYLES = {
    "high": {"label": "High", "color": "#D93025", "background": "#FCE8E6"},
    "medium": {"label": "Medium", "color": "#F29900", "background": "#FFF4E5"},
    "low": {"label": "Low", "color": "#188038", "background": "#E6F4EA"},
    "unknown": {"label": "Unknown", "color": "#5F6368", "background": "#F1F3F4"},
}

INPUT_TYPE_LABELS = {
    "text": "Text",
    "link": "Link",
    "image": "Image",
    "speech": "Speech",
    "unknown": "Unknown",
}

SEVERITY_LABELS = {
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "unknown": "Unknown",
}


def _risk_style(risk_level: str) -> dict:
    return RISK_STYLES.get(risk_level, RISK_STYLES["unknown"])


def _input_type_label(input_type: str) -> str:
    return INPUT_TYPE_LABELS.get(input_type, INPUT_TYPE_LABELS["unknown"])


def _severity_label(severity: str) -> str:
    return SEVERITY_LABELS.get(severity, SEVERITY_LABELS["unknown"])


def _limit_text(value: str, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def _limited_items(items: list[str], limit: int, default: str) -> list[str]:
    visible_items = [_limit_text(item, 120) for item in items if str(item).strip()][:limit]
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
                    {"type": "text", "text": "-", "size": "sm", "color": color, "flex": 0},
                    {"type": "text", "text": item, "wrap": True, "size": "sm", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def _build_interaction_section(interactions: list[dict]) -> dict:
    contents = [
        {"type": "text", "text": "Interaction Warnings", "weight": "bold", "size": "sm", "color": "#202124"},
    ]
    for interaction in interactions[:3]:
        subject = _limit_text(interaction.get("subject", ""), 40)
        object_ = _limit_text(interaction.get("object", ""), 40)
        severity = interaction.get("severity", "unknown")
        description = _limit_text(interaction.get("description", ""), 80)
        contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": f"{subject} x {object_}", "wrap": True, "size": "sm", "color": "#D93025", "weight": "bold"},
                    {"type": "text", "text": f"Severity: {_severity_label(severity)}", "wrap": True, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": f"Reason: {description}", "wrap": True, "size": "xs", "color": "#3C4043"},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def _build_knowledge_message(status: str) -> dict | None:
    if status == "disabled":
        return None
    if status == "not_found":
        text = "No matching interaction was found in the local dataset. This does not prove safety."
    elif status in {"failed", "unavailable"}:
        text = "Knowledge Retrieval could not complete. This report used semantic analysis only."
    else:
        return None
    return {
        "type": "text",
        "text": text,
        "wrap": True,
        "size": "sm",
        "color": "#5F6368",
    }


def _knowledge_source_label(source: str) -> str | None:
    labels = {
        "local_csv": "知識來源：本地 CSV",
        "neo4j": "知識來源：Neo4j 知識圖譜",
        "local_csv_fallback": "知識來源：Neo4j 連線失敗，已改用本地 CSV",
    }
    return labels.get(source)


def build_risk_report_flex(report: dict) -> dict:
    risk_level = report.get("risk_level", "unknown")
    style = _risk_style(risk_level)
    summary = report.get(
        "summary",
        "The input did not provide enough structured evidence for a confident risk level.",
    )
    suggestion = report.get(
        "suggestion",
        "Do not use this result as medical advice. Confirm important decisions with qualified professionals.",
    )
    main_claims = _limited_items(
        report.get("main_claims", []),
        3,
        "No explicit health claim was extracted.",
    )
    risk_signals = _limited_items(
        report.get("risk_signals", []),
        4,
        "No major claim risk signal was detected.",
    )
    interaction_warnings = report.get("interaction_warnings", []) or []
    knowledge_status = report.get("knowledge_status", "disabled")
    knowledge_source_label = _knowledge_source_label(report.get("knowledge_source", "disabled"))
    interaction_message = _build_knowledge_message(knowledge_status)
    input_label = _input_type_label(report.get("input_type", "unknown"))

    body_contents = [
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
                    "text": f"Risk Level: {style['label']}",
                    "weight": "bold",
                    "size": "xl",
                    "color": style["color"],
                },
                {
                    "type": "text",
                    "text": f"Input: {input_label}",
                    "size": "xs",
                    "color": "#5F6368",
                },
            ],
        },
        {"type": "text", "text": _limit_text(summary, 240), "wrap": True, "size": "sm", "color": "#202124"},
        {"type": "separator", "color": "#E0E0E0"},
        _section("Main Claims", main_claims, style["color"]),
        {"type": "separator", "color": "#E0E0E0"},
        _section("Risk Signals", risk_signals, style["color"]),
    ]

    if knowledge_source_label:
        body_contents.extend(
            [
                {"type": "separator", "color": "#E0E0E0"},
                {
                    "type": "text",
                    "text": knowledge_source_label,
                    "wrap": True,
                    "size": "sm",
                    "color": "#5F6368",
                },
            ]
        )

    if interaction_warnings:
        body_contents.extend(
            [
                {"type": "separator", "color": "#E0E0E0"},
                _build_interaction_section(interaction_warnings),
            ]
        )
    elif interaction_message:
        body_contents.extend(
            [
                {"type": "separator", "color": "#E0E0E0"},
                interaction_message,
            ]
        )

    body_contents.extend(
        [
            {"type": "separator", "color": "#E0E0E0"},
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "Suggestion", "weight": "bold", "size": "sm", "color": "#202124"},
                    {"type": "text", "text": _limit_text(suggestion, 240), "wrap": True, "size": "sm", "color": "#3C4043"},
                ],
            },
        ]
    )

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
                    "text": "Health Risk Analysis",
                    "weight": "bold",
                    "size": "lg",
                    "color": "#FFFFFF",
                },
                {
                    "type": "text",
                    "text": "AI-assisted screening report",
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
            "contents": body_contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "backgroundColor": "#F8F9FA",
            "contents": [
                {
                    "type": "text",
                    "text": "Reference only. This is not medical advice; consult a qualified professional.",
                    "wrap": True,
                    "size": "xs",
                    "color": "#5F6368",
                }
            ],
        },
    }
