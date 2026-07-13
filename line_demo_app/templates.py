RISK_STYLES = {
    "high": {"color": "#D93025", "background": "#FCE8E6"},
    "medium": {"color": "#F29900", "background": "#FFF4E5"},
    "low": {"color": "#188038", "background": "#E6F4EA"},
    "unknown": {"color": "#5F6368", "background": "#F1F3F4"},
}

RISK_LEVEL_LABELS = {
    "high": "高",
    "medium": "中",
    "low": "低",
    "unknown": "未知",
}

INPUT_TYPE_LABELS = {
    "text": "文字",
    "link": "連結",
    "url": "連結",
    "image": "圖片",
    "speech": "語音",
    "audio": "語音",
    "unknown": "未知",
}

VALIDITY_LABELS = {
    "valid": "有效／核可",
    "expired": "已失效",
    "revoked": "已註銷或廢止",
    "unknown": "未知",
}


def translate_risk_level(risk_level: str) -> str:
    key = str(risk_level or "unknown").strip().lower()
    return RISK_LEVEL_LABELS.get(key, RISK_LEVEL_LABELS["unknown"])


def translate_input_type(input_type: str) -> str:
    key = str(input_type or "unknown").strip().lower()
    return INPUT_TYPE_LABELS.get(key, INPUT_TYPE_LABELS["unknown"])


def _risk_style(risk_level: str) -> dict:
    key = str(risk_level or "unknown").strip().lower()
    return RISK_STYLES.get(key, RISK_STYLES["unknown"])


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
                    {"type": "text", "text": "•", "size": "sm", "color": color, "flex": 0},
                    {"type": "text", "text": item, "wrap": True, "size": "sm", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def _build_interaction_section(interactions: list[dict]) -> dict:
    contents = [
        {"type": "text", "text": "食藥／保健品交互作用", "weight": "bold", "size": "sm", "color": "#202124"},
    ]
    for interaction in interactions[:3]:
        subject = _limit_text(interaction.get("subject", ""), 40)
        object_ = _limit_text(interaction.get("object", ""), 40)
        severity = translate_risk_level(interaction.get("severity", "unknown"))
        description = _limit_text(interaction.get("description", ""), 90)
        contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": f"⚠ {subject} × {object_}", "wrap": True, "size": "sm", "color": "#D93025", "weight": "bold"},
                    {"type": "text", "text": f"風險：{severity}", "wrap": True, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": f"原因：{description}", "wrap": True, "size": "xs", "color": "#3C4043"},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def _build_claim_keyword_section(warnings: list[dict]) -> dict:
    contents = [
        {"type": "text", "text": "可疑宣稱關鍵詞", "weight": "bold", "size": "sm", "color": "#202124"},
    ]
    for warning in warnings[:4]:
        keyword = _limit_text(warning.get("keyword", ""), 40)
        category = _limit_text(warning.get("category", ""), 60)
        reason = _limit_text(warning.get("reason", ""), 90)
        contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": f"⚠ 關鍵詞：{keyword}", "wrap": True, "size": "sm", "color": "#D93025", "weight": "bold"},
                    {"type": "text", "text": f"類型：{category}", "wrap": True, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": f"原因：{reason}", "wrap": True, "size": "xs", "color": "#3C4043"},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def _build_product_query_section(products: list[dict]) -> dict:
    contents = [
        {"type": "text", "text": "產品查詢", "weight": "bold", "size": "sm", "color": "#202124"},
        {"type": "text", "text": "以下為目前資料中證況顯示為核可的產品紀錄，不代表購買推薦。", "wrap": True, "size": "xs", "color": "#D93025"},
    ]
    for product in products[:3]:
        name = _limit_text(product.get("product_name", ""), 50)
        status = _limit_text(product.get("certificate_status", ""), 40)
        validity = VALIDITY_LABELS.get(
            str(product.get("certificate_validity") or "unknown").lower(),
            VALIDITY_LABELS["unknown"],
        )
        warning = _limit_text(product.get("certificate_status_warning", ""), 100)
        company = _limit_text(product.get("company_name", ""), 60)
        ingredients = _limit_text(product.get("functional_ingredients", ""), 100)
        contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": name, "wrap": True, "size": "sm", "color": "#202124", "weight": "bold"},
                    {"type": "text", "text": f"申請商：{company}", "wrap": True, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": f"成分：{ingredients}", "wrap": True, "size": "xs", "color": "#3C4043"},
                    {"type": "text", "text": f"證況：{status}", "wrap": True, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": f"許可證狀態：{validity}", "wrap": True, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": warning, "wrap": True, "size": "xs", "color": "#3C4043"},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "sm", "contents": contents}


def _build_knowledge_message(status: str) -> dict | None:
    if status == "disabled":
        return None
    if status == "not_found":
        text = "目前知識庫未找到明確交互作用，但不代表一定安全。"
    elif status in {"failed", "unavailable"}:
        text = "知識檢索暫時無法使用，本次結果僅依輸入內容進行初步分析。"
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
        "local_csv_fallback": "知識來源：本地 CSV（Neo4j 暫時無法使用）",
    }
    return labels.get(source)


def build_risk_report_flex(report: dict) -> dict:
    risk_level = report.get("risk_level", "unknown")
    style = _risk_style(risk_level)
    summary = report.get(
        "summary",
        "目前資訊不足，無法完整判斷風險。",
    )
    suggestion = report.get(
        "suggestion",
        "建議不要僅依此內容判斷；若涉及疾病、用藥或身體不適，請諮詢醫師或藥師。",
    )
    main_claims = _limited_items(
        report.get("main_claims", []),
        3,
        "未擷取到明確健康宣稱。",
    )
    risk_signals = _limited_items(
        report.get("risk_signals", []),
        4,
        "目前未偵測到明顯高風險訊號，但不代表內容一定安全。",
    )
    interaction_warnings = report.get("interaction_warnings", []) or []
    claim_keyword_warnings = report.get("claim_keyword_warnings", []) or []
    product_results = (
        report.get("product_query_results")
        or report.get("product_results")
        or report.get("health_food_products")
        or []
    )
    knowledge_status = report.get("knowledge_status", "disabled")
    knowledge_source_label = _knowledge_source_label(report.get("knowledge_source", "disabled"))
    interaction_message = _build_knowledge_message(knowledge_status)
    input_label = translate_input_type(report.get("input_type", "unknown"))
    risk_label = translate_risk_level(risk_level)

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
                    "text": f"風險等級：{risk_label}",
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
        {"type": "text", "text": _limit_text(summary, 240), "wrap": True, "size": "sm", "color": "#202124"},
        {"type": "separator", "color": "#E0E0E0"},
        _section("主要宣稱", main_claims, style["color"]),
        {"type": "separator", "color": "#E0E0E0"},
        _section("風險訊號", risk_signals, style["color"]),
    ]

    if claim_keyword_warnings:
        body_contents.extend(
            [
                {"type": "separator", "color": "#E0E0E0"},
                _build_claim_keyword_section(claim_keyword_warnings),
            ]
        )

    if product_results:
        body_contents.extend(
            [
                {"type": "separator", "color": "#E0E0E0"},
                _build_product_query_section(product_results),
            ]
        )

    if knowledge_source_label and knowledge_status != "disabled":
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
                    {"type": "text", "text": "建議", "weight": "bold", "size": "sm", "color": "#202124"},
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
                    "text": "保健食品風險分析",
                    "weight": "bold",
                    "size": "lg",
                    "color": "#FFFFFF",
                },
                {
                    "type": "text",
                    "text": "AI 輔助初步篩檢報告",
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
                    "text": "本結果僅供初步風險篩檢與學術展示使用，不能取代醫師、藥師或其他專業判斷。",
                    "wrap": True,
                    "size": "xs",
                    "color": "#5F6368",
                }
            ],
        },
    }


def build_source_flex(sources: list[dict], disclaimer: str = "") -> dict:
    body = []
    for index, source in enumerate(sources[:5], 1):
        body.extend([
            {"type": "text", "text": f"{index}. {source.get('title', '')}", "weight": "bold", "wrap": True, "size": "sm"},
            {"type": "text", "text": f"發布單位：{source.get('organization', '')}", "wrap": True, "size": "xs", "color": "#5F6368"},
            {"type": "text", "text": f"支援內容：{'、'.join(source.get('supports') or [])}", "wrap": True, "size": "xs", "color": "#3C4043"},
            {"type": "button", "height": "sm", "style": "link", "action": {"type": "uri", "label": "查看官方資料", "uri": source["url"]}},
            {"type": "separator", "color": "#E0E0E0"},
        ])
    if not body:
        body.append({
            "type": "text",
            "text": "本次結果尚未連結到已驗證的政府或醫院官方資料，請勿僅依此結果做健康或購買決定。",
            "wrap": True, "size": "sm", "color": "#D93025",
        })
    return {
        "type": "bubble", "size": "mega",
        "header": {"type": "box", "layout": "vertical", "backgroundColor": "#1565C0", "paddingAll": "18px", "contents": [
            {"type": "text", "text": "官方資料來源", "weight": "bold", "size": "xl", "color": "#FFFFFF"}]},
        "body": {"type": "box", "layout": "vertical", "paddingAll": "18px", "spacing": "md", "contents": body},
        "footer": {"type": "box", "layout": "vertical", "paddingAll": "14px", "contents": [{
            "type": "text", "text": disclaimer or "以下為本次分析實際引用來源，請以官方頁面最新內容為準。",
            "wrap": True, "size": "xs", "color": "#5F6368"}]},
    }


def _info_bubble(title: str, subtitle: str, sections: list[dict], color: str = "#1565C0") -> dict:
    return {
        "type": "bubble", "size": "mega",
        "header": {"type": "box", "layout": "vertical", "paddingAll": "18px", "backgroundColor": color, "contents": [
            {"type": "text", "text": title, "weight": "bold", "size": "lg", "color": "#FFFFFF", "wrap": True},
            {"type": "text", "text": subtitle, "size": "xs", "color": "#FFFFFF", "wrap": True}]},
        "body": {"type": "box", "layout": "vertical", "paddingAll": "18px", "spacing": "md", "contents": sections},
        "footer": {"type": "box", "layout": "vertical", "paddingAll": "14px", "backgroundColor": "#F8F9FA", "contents": [
            {"type": "text", "text": "官方資料來源將於下一則訊息提供。", "wrap": True, "size": "xs", "color": "#5F6368"}]},
    }


def _label_text(label: str, value: str, color: str = "#202124") -> dict:
    return {"type": "text", "text": f"{label}：{value or '目前資料未提供'}", "wrap": True, "size": "sm", "color": color}


def _input_analysis(report: dict) -> list[dict]:
    return [{"type": "text", "text": "輸入內容分析", "weight": "bold", "size": "sm"}, _label_text("查詢目的", report.get("input_analysis", "")), {"type": "separator"}]


def build_risk_level_hero_box(risk_level: str, input_type: str | None = None) -> dict:
    """Build the prominent risk summary used only by risk-bearing reports."""
    key = str(risk_level or "unknown").strip().lower()
    styles = {
        "high": {"background": "#FBEAEA", "color": "#D93025"},
        "medium": {"background": "#FFF4E5", "color": "#E37400"},
        "low": {"background": "#EAF7EE", "color": "#1E8E3E"},
        "unknown": {"background": "#F1F3F4", "color": "#5F6368"},
    }
    style = styles.get(key, styles["unknown"])
    contents = [{
        "type": "text",
        "text": f"風險等級：{translate_risk_level(key)}",
        "weight": "bold",
        "size": "xxl",
        "color": style["color"],
        "wrap": True,
    }]
    if input_type:
        contents.append({
            "type": "text",
            "text": f"輸入類型：{translate_input_type(input_type)}",
            "size": "sm",
            "color": "#5F6368",
            "wrap": True,
        })
    return {
        "type": "box",
        "layout": "vertical",
        "margin": "lg",
        "paddingAll": "18px",
        "cornerRadius": "16px",
        "spacing": "sm",
        "backgroundColor": style["background"],
        "contents": contents,
    }


def build_product_query_flex(report: dict) -> dict:
    sections = _input_analysis(report) + [_label_text("查詢主題", report.get("query_subject", ""))]
    for product in (report.get("products") or [])[:5]:
        sections.extend([
            {"type": "separator"},
            _label_text("產品名稱", product.get("product_name", "")),
            _label_text("申請商", product.get("company_name", "")),
            _label_text("許可證字號", product.get("certificate_no", "")),
            _label_text("主要成分", product.get("functional_ingredients", "")),
            _label_text("核准功效", product.get("health_effect", "")),
            _label_text("證況", product.get("certificate_status", "")),
        ])
    sections.extend([{"type": "separator"}, _label_text("警示提醒", report.get("product_disclaimer", ""), "#D93025")])
    return _info_bubble(report.get("title", "保健食品產品查詢"), report.get("subtitle", "AI 輔助官方資料整理"), sections)


def build_registration_query_flex(report: dict) -> dict:
    labels = {"valid": "有效核可", "expired": "失效", "revoked": "註銷／撤銷／廢止", "not_found": "未查到", "multiple_matches": "多筆相符", "unknown": "未知"}
    status = report.get("registration_status", "unknown")
    sections = _input_analysis(report) + [_label_text("登記狀態", labels.get(status, "未知")), _label_text("提醒", report.get("summary", ""))]
    for product in (report.get("products") or [])[:5]:
        sections.extend([{"type": "separator"}, _label_text("產品名稱", product.get("product_name", "")), _label_text("許可證字號", product.get("certificate_no", "")), _label_text("申請商", product.get("company_name", "")), _label_text("證況", product.get("certificate_status", "")), _label_text("核可日期", product.get("approval_date", ""))])
    return _info_bubble(report.get("title", "保健食品登記查詢"), report.get("subtitle", "AI 輔助官方資料整理"), sections)


def build_ingredient_effect_flex(report: dict) -> dict:
    join = lambda values: "、".join(str(value) for value in values if value)
    sections = _input_analysis(report) + [
        _label_text("成分", join(report.get("ingredients") or [])),
        _label_text("核准功效", join(report.get("approved_effects") or [])),
        _label_text("核准宣稱", join(report.get("approved_claims") or [])),
        _label_text("警語", join(report.get("warnings") or [])),
        _label_text("注意事項", join(report.get("notices") or [])),
    ]
    return _info_bubble(report.get("title", "成分與功效查詢"), report.get("subtitle", "AI 輔助官方資料整理"), sections)


def build_interaction_query_flex(report: dict) -> dict:
    sections = [build_risk_level_hero_box(report.get("risk_level", "unknown"), report.get("input_type"))] + _input_analysis(report)
    mode = report.get("interaction_query_mode", "open_ended")
    visible = (report.get("interaction_warnings") or [])[:1 if mode == "specific_pair" else 3]
    for item in visible:
        sections.extend([{"type": "separator"}, _label_text("交互作用對象", f"{item.get('subject', '')} × {item.get('object', '')}"), _label_text("嚴重程度", translate_risk_level(item.get("severity", "unknown"))), _label_text("原因", item.get("reason", "")), _label_text("直接回答" if mode == "specific_pair" else "建議", item.get("recommendation", ""))])
    if mode == "specific_pair" and not visible:
        sections.extend([{"type": "separator"}, _label_text("查詢結果", report.get("summary", "")), _label_text("直接回答", report.get("suggestion", ""))])
    sections.extend([{"type": "separator"}, _label_text("免責聲明", report.get("suggestion", ""))])
    return _info_bubble(report.get("title", "食藥／保健品交互作用分析"), report.get("subtitle", "AI 輔助官方資料整理"), sections, "#D93025")


def build_claim_analysis_flex(report: dict) -> dict:
    sections = [build_risk_level_hero_box(report.get("risk_level", "unknown"), report.get("input_type"))] + _input_analysis(report)
    for claim in (report.get("detected_claims") or [])[:3]: sections.append(_label_text("可疑宣稱", claim))
    for warning in (report.get("claim_keyword_warnings") or [])[:4]:
        sections.extend([_label_text("關鍵詞", warning.get("keyword", "")), _label_text("判斷原因", warning.get("reason", ""))])
    sections.extend([_label_text("分析摘要", report.get("summary", "")), _label_text("建議", report.get("suggestion", ""))])
    return _info_bubble(report.get("title", "宣稱內容分析"), report.get("subtitle", "AI 輔助官方資料整理"), sections, "#D93025")


def build_general_query_flex(report: dict) -> dict:
    return _info_bubble(report.get("title", "健康資訊查詢"), report.get("subtitle", "AI 輔助官方資料整理"), _input_analysis(report) + [_label_text("摘要", report.get("summary", ""))])


def build_flex_for_report(report: dict) -> dict:
    builders = {
        "product_query": build_product_query_flex,
        "registration_query": build_registration_query_flex,
        "ingredient_effect_query": build_ingredient_effect_flex,
        "interaction_query": build_interaction_query_flex,
        "claim_analysis": build_claim_analysis_flex,
        "general_query": build_general_query_flex,
    }
    return builders.get(report.get("intent_type"), build_general_query_flex)(report)
