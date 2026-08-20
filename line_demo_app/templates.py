# 風險層級樣式與中文標籤（畫面全面改為繁體中文，且顏色需一眼可辨識）
RISK_STYLES = {
    "high": {"label": "高風險", "color": "#D93025", "background": "#FCE8E6"},
    "medium": {"label": "中風險", "color": "#F29900", "background": "#FFF4E5"},
    "low": {"label": "低風險", "color": "#188038", "background": "#E6F4EA"},
    "unknown": {"label": "無法判定", "color": "#5F6368", "background": "#F1F3F4"},
}

INPUT_TYPE_LABELS = {
    "text": "文字輸入",
    "link": "網址連結",
    "image": "拍照辨識",
    "speech": "語音辨識",
    "unknown": "未知輸入類型",
}

# A2 — True Compact UX audit 發現：上一輪只改了 report_agent.py 內部用的
# user-facing severity 字樣，這份 templates.py 自己的 SEVERITY_LABELS（供
# _build_interaction_section()／_effect_caution_section() 這兩個 templates.py
# 本地函式使用，與 report_agent.py 同名函式是兩個不同函式）沒有一起改，
# 導致真實 LINE 的 interaction_query 卡片（build_interaction_flex() 在
# report 沒有 interaction_section 欄位時會 fallback 用到這裡，見下方
# _build_interaction_section() 的說明）仍然顯示「嚴重程度：高」。這裡才是
# 真正外露給使用者看的欄位，backend severity（high/medium/low）完全不變。
SEVERITY_LABELS = {
    "high": "需特別留意",
    "medium": "建議留意",
    "low": "一般注意",
    "unknown": "建議留意",
}

# ---------------------------------------------------------------------------
# 字卡重整（Flex Message 視覺整理）用的柔和色盤。
#
# 規則：每張卡只用「該次狀態的一種主要提示色」，且只能小範圍使用（header／
# 狀態文字／icon／左側色條／主要按鈕），不得整張卡大面積填色，也不得同一張
# 卡同時出現紅黃綠。這裡刻意獨立於既有 RISK_STYLES（沿用給 build_risk_report_flex
# 等既有卡片使用，避免大規模改動已測試通過的既有卡片配色），只給本輪新增／
# 調整的卡片（Ingredient Risk／Insufficient／詐騙警示 header）使用。
# ---------------------------------------------------------------------------
CARD_ACCENT_COLORS = {
    "low": "#7FA98B",
    "medium": "#C79A4A",
    "high": "#C9786F",
    "general": "#7189A6",
    "insufficient": "#8B8580",
}
TEXT_PRIMARY_COLOR = "#333333"
TEXT_SECONDARY_COLOR = "#666666"
CARD_BACKGROUND_COLOR = "#FFFFFF"
CARD_SECONDARY_BLOCK_COLOR = "#F6F7F8"
RISK_LEVEL_LABEL_FALLBACK = {"low": "低風險", "medium": "中度注意", "high": "高風險"}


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


def _ingredient_item_lines(items: list[dict], limit: int = 6) -> list[str]:
    """把 ingredient_items（見 report_agent.py）轉成顯示文字：中文名稱在前、
    英文原文在後；查無受控中文對照時顯示原文並標註「中文名稱待確認」，
    不可以只顯示未翻譯的全大寫英文原料。
    """
    lines = []
    for item in items[:limit]:
        raw_name = str(item.get("raw_name") or "").strip()
        zh_name = item.get("zh_name")
        if zh_name:
            lines.append(_limit_text(f"{zh_name}（{raw_name}）" if raw_name else zh_name, 120))
        else:
            lines.append(_limit_text(f"{raw_name}（中文名稱待確認）" if raw_name else "中文名稱待確認", 120))
    return lines or ["尚無資料"]


def _section(title: str, items: list[str], color: str, item_size: str = "md", title_size: str = "md") -> dict:
    """條列式段落。item_size/title_size 預設從 sm 提高為 md，讓長輩用戶更容易閱讀。"""
    contents = [
        {"type": "text", "text": title, "weight": "bold", "size": title_size, "color": "#202124"}
    ]
    for item in items:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "•", "size": item_size, "color": color, "flex": 0, "weight": "bold"},
                    {"type": "text", "text": item, "wrap": True, "size": item_size, "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


def _build_interaction_section(interactions: list[dict]) -> dict:
    contents = [
        {"type": "text", "text": "交互作用警示", "weight": "bold", "size": "lg", "color": "#D93025"},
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
                    {"type": "text", "text": f"{subject} × {object_}", "wrap": True, "size": "lg", "color": "#D93025", "weight": "bold"},
                    {"type": "text", "text": f"嚴重程度：{_severity_label(severity)}", "wrap": True, "size": "md", "color": "#5F6368"},
                    {"type": "text", "text": f"可能原因：{description}", "wrap": True, "size": "md", "color": "#3C4043"},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


_INTERACTION_CONTEXT_COLORS = {
    "product_only": "#5F6368",
    "pair_query": "#F29900",
    "confirmed_co_use": "#D93025",
    "uncertain": "#5F6368",
}


def _build_interaction_context_box(report: dict) -> dict | None:
    """依 report_agent.generate_demo_report()／generate_interaction_report()
    算出的 interaction_context_status（product_only／pair_query／
    confirmed_co_use／uncertain，圖片／語音／文字共用同一套判定）組出對應的
    區塊。舊格式（沒有 interaction_context_status，例如舊版測試直接建構的
    report dict）回傳 None，由呼叫端 fallback 回既有的「交互作用警示」區塊，
    維持向後相容。
    """
    status = report.get("interaction_context_status")
    section = report.get("interaction_section")
    if not status or not section:
        return None

    color = _INTERACTION_CONTEXT_COLORS.get(status, "#5F6368")
    contents = [
        {"type": "text", "text": section.get("title", ""), "weight": "bold", "size": "lg", "color": color},
        {"type": "text", "text": _limit_text(section.get("summary", ""), 200), "wrap": True, "size": "md", "color": "#3C4043"},
    ]
    for item in (section.get("items") or [])[:3]:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "•", "size": "md", "color": color, "flex": 0, "weight": "bold"},
                    {"type": "text", "text": _limit_text(item, 160), "wrap": True, "size": "md", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


def _build_profile_alert_box(report: dict) -> dict | None:
    """LINE 個人化安全設定檔 MVP：「依您的設定提醒」獨立區塊。只有
    report_agent 判定有可顯示內容（profile_alert_section 非 None）時才渲染，
    固定附上「個人設定資料：由您自行提供」與最後更新時間，不得標示為 TFDA
    官方資料、醫療紀錄或系統驗證結果。
    """
    section = report.get("profile_alert_section")
    if not section or not section.get("items"):
        return None

    contents = [
        {"type": "text", "text": section.get("title", "依您的設定提醒"), "weight": "bold", "size": "lg", "color": "#1A73E8"},
    ]
    for item in section["items"][:5]:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "•", "size": "md", "color": "#1A73E8", "flex": 0, "weight": "bold"},
                    {"type": "text", "text": _limit_text(item, 200), "wrap": True, "size": "md", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    contents.append(
        {"type": "text", "text": _limit_text(section.get("source_note", ""), 120), "wrap": True, "size": "xs", "color": "#5F6368"}
    )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


def _thick_divider() -> dict:
    """區隔「摘要／重點／建議」與「詳細資訊」等主要段落用的視覺分隔線。"""
    return {"type": "text", "text": "────────────", "size": "xs", "color": "#BDBDBD", "align": "center"}


def _build_summary_intro(
    report: dict,
    accent_color: str,
    background_color: str,
    extra_line: str | None = None,
) -> list[dict]:
    """親切開場 → 一句話結論 → AI 分析摘要 → 本次重點 → 呷安心建議，長輩友善版面統一由此組出，供每張卡共用。

    使用者要求「先看懂結果，再看細節」：AI 分析摘要是一段自然語言段落（不是條列），
    本次重點與呷安心建議才用條列呈現，之後才輪到詳細產品資訊。
    """
    greeting = report.get("greeting") or "😊 我幫您查詢完成囉！"
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次分析未能得出明確結論。"
    ai_summary = report.get("ai_summary") or "本次分析未能整理出明確的摘要說明，建議提供更完整的內容再查詢一次。"
    # Answer-First, Compact UX Patch Task D／G：主卡「本次重點」最多 3 點，
    # 完整清單仍保留在 report["key_points"]／backend，不從資料裡刪除。
    key_points = _limited_items(report.get("key_points", []), 3, "本次分析未能整理出明確的重點。")
    recommendations = _limited_items(report.get("recommendations", []), 3, "本分析結果僅供參考，請自行留意產品標示與相關警語。")

    conclusion_contents = [
        {
            "type": "text",
            "text": f"{conclusion_emoji} {conclusion_text}",
            "weight": "bold",
            "size": "xl",
            "wrap": True,
            "color": accent_color,
        },
    ]
    if extra_line:
        conclusion_contents.append({"type": "text", "text": extra_line, "size": "sm", "color": "#5F6368"})

    return [
        {"type": "text", "text": greeting, "weight": "bold", "size": "xl", "wrap": True, "color": "#202124"},
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": conclusion_contents,
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "📝 AI 分析摘要", "weight": "bold", "size": "md", "color": "#202124"},
                {"type": "text", "text": ai_summary, "wrap": True, "size": "lg", "color": "#3C4043"},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("📌 本次重點", key_points, accent_color, item_size="lg"),
        {"type": "separator", "color": "#E0E0E0"},
        _section("💡 呷安心建議", recommendations, "#188038", item_size="lg"),
        _thick_divider(),
    ]


def _build_knowledge_message(status: str) -> dict | None:
    if status == "disabled":
        return None
    if status == "not_found":
        text = "本次未在知識庫中比對到已知的交互作用資料，這不代表產品絕對安全。"
    elif status in {"failed", "unavailable"}:
        text = "知識庫查詢本次未能完成，本報告僅根據語意分析結果產生。"
    else:
        return None
    return {
        "type": "text",
        "text": text,
        "wrap": True,
        "size": "lg",
        "color": "#5F6368",
    }


_SCAM_RISK_ACCENT_COLORS = {
    "high": CARD_ACCENT_COLORS["high"],
    "medium": CARD_ACCENT_COLORS["medium"],
    "low": CARD_ACCENT_COLORS["low"],
    "unknown": CARD_ACCENT_COLORS["general"],
}


def _build_scam_warning_flex(report: dict) -> dict:
    """詐騙／可疑廣告警示卡（P0：明確詐騙／可疑廣告詢問被 product_query 搶走）。

    primary intent 是「這是不是詐騙／這廣告可信嗎」時使用；句子裡出現的
    產品名稱只作為 verification target（查證證據之一），不會因為資料庫
    查無資料就宣稱「已確認為詐騙」，也不會因為辨識到產品名稱就改回產品
    查詢卡。分五區：風險判斷／可疑宣稱／可疑話術／查證結果／建議。
    """
    risk_level = report.get("risk_level", "unknown")
    # 詐騙警示卡只用「該次風險等級對應的一種主要提示色」，且只在 header／
    # 風險判斷文字這類小範圍元素使用；high 不得用大面積鮮紅，改用柔和的
    # 乾燥玫瑰色（見 CARD_ACCENT_COLORS），其餘區塊一律用中性灰階文字，
    # 不會同一張卡同時出現紅黃綠三色。
    accent_color = _SCAM_RISK_ACCENT_COLORS.get(risk_level, _SCAM_RISK_ACCENT_COLORS["unknown"])
    scam_risk_badge = report.get("scam_risk_badge") or "⚪ 資訊不足，建議提供更完整內容以利判斷"

    # Answer-First, Compact UX Patch Task D／G：主卡最多顯示 Top 3 可疑訊號，
    # 完整清單仍保留在 report["scam_suspicious_claims"]／["scam_sales_tactics"]
    # （backend／Analysis Context），不從資料裡刪除，只是主卡不一次全部顯示。
    suspicious_claims = _limited_items(
        [f"{item.get('text', '')}\n　→ {item.get('note', '')}" for item in report.get("scam_suspicious_claims", [])],
        3,
        "本次輸入內容中未偵測到明確的療效／醫療相關宣稱字詞。",
    )
    sales_tactics = _limited_items(
        [f"{item.get('text', '')}\n　→ {item.get('note', '')}" for item in report.get("scam_sales_tactics", [])],
        3,
        "本次輸入內容中未偵測到明確的銷售話術字詞。",
    )

    verification_result = report.get("scam_verification_result") or {}
    verification_product_name = verification_result.get("product_name") or "本次未辨識出明確的產品名稱"
    verification_source_details = _limited_items(
        verification_result.get("source_details", []), 5, "本次未執行產品資料查證。"
    )
    verification_message = verification_result.get("message") or "查無資料不代表已確認為詐騙。"

    advice_items = _limited_items(
        report.get("scam_advice", []), 6, "重要決策請諮詢專業人士，不要僅依廣告內容購買。"
    )

    body_contents = [
        {"type": "text", "text": "😟 這則訊息可能需要您多加留意", "weight": "bold", "size": "xl", "wrap": True, "color": "#202124"},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "🚨 風險判斷", "weight": "bold", "size": "md", "color": "#202124"},
                {"type": "text", "text": scam_risk_badge, "wrap": True, "size": "lg", "weight": "bold", "color": accent_color},
            ],
        },
        _thick_divider(),
        # 其餘區塊一律用中性灰階（TEXT_SECONDARY_COLOR）而非各自的紅／橙／綠，
        # 避免同一張卡同時出現紅黃綠三色；「一種主要提示色」只用在 header／
        # 風險判斷文字這兩處小範圍元素。
        _section("⚠️ 可疑宣稱", suspicious_claims, TEXT_SECONDARY_COLOR, item_size="md"),
        _thick_divider(),
        _section("📣 可疑話術", sales_tactics, TEXT_SECONDARY_COLOR, item_size="md"),
        _thick_divider(),
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "🔎 查證結果", "weight": "bold", "size": "md", "color": "#202124"},
                {"type": "text", "text": f"產品：{_limit_text(verification_product_name, 60)}", "wrap": True, "size": "md", "color": "#3C4043"},
                *[
                    {"type": "text", "text": line, "wrap": True, "size": "md", "color": "#3C4043"}
                    for line in verification_source_details
                ],
                {"type": "text", "text": _limit_text(verification_message, 260), "wrap": True, "size": "sm", "color": "#5F6368"},
            ],
        },
        _thick_divider(),
        _section("💡 建議", advice_items, TEXT_SECONDARY_COLOR, item_size="md"),
    ]

    flex_content = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "sm",
            "backgroundColor": accent_color,
            "contents": [
                {"type": "text", "text": "詐騙／可疑廣告警示", "weight": "bold", "size": "xxl", "color": "#FFFFFF", "wrap": True},
                {"type": "text", "text": "可疑宣稱、詐騙話術與查證結果", "size": "sm", "color": "#FFFFFF"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "lg",
            "contents": body_contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "backgroundColor": "#F8F9FA",
            "contents": [
                {
                    "type": "text",
                    "text": "本結果僅為 AI 初步篩檢之可疑訊號提示，非官方詐騙認定，僅供參考。",
                    "wrap": True,
                    "size": "sm",
                    "color": "#5F6368",
                }
            ],
        },
    }
    return flex_content


def build_ingredient_risk_flex(risk_view: dict) -> dict:
    """成分風險摘要卡（Ingredient Risk Flex）：Product Verification 卡片
    「查看成分風險」postback 之後顯示的延伸查詢結果。

    輸入是 report_agent.py::build_ingredient_risk_view() 已經轉換好的精簡
    schema（risk_level／risk_label／headline／ingredients_to_watch／reasons／
    recommendation／sources），這裡純粹只負責排版，不做任何風險判斷；
    畫面只顯示 low／medium／high 對應的中文字，不出現任何內部數字分數。
    """
    risk_level = risk_view.get("risk_level") or "low"
    risk_label = risk_view.get("risk_label") or RISK_LEVEL_LABEL_FALLBACK.get(risk_level, "低風險")
    accent_color = CARD_ACCENT_COLORS.get(risk_level, CARD_ACCENT_COLORS["low"])

    headline = risk_view.get("headline") or "已為您整理成分風險摘要。"
    ingredients_to_watch = _limited_items(
        risk_view.get("ingredients_to_watch", []), 5, "本次未取得可驗證的成分資料。"
    )
    reasons = _limited_items(
        risk_view.get("reasons", []), 3, "目前資料庫未比對到已知的交互作用紀錄，但這不代表完全沒有風險。"
    )
    recommendation = risk_view.get("recommendation") or "如有疑慮，請諮詢醫師或藥師，不要僅依本結果自行判斷。"
    sources = _limited_items(risk_view.get("sources", []), 4, "產品資料庫")
    # Task 5：圖片／頁面辨識出的成分 ≠ 官方產品紀錄，這裡明確標示證據來源，
    # 不讓使用者誤以為每一筆都已經過官方資料驗證。
    evidence_note = risk_view.get("evidence_note")

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": risk_label, "weight": "bold", "size": "sm", "color": accent_color},
                {"type": "text", "text": _limit_text(headline, 80), "wrap": True, "size": "lg", "weight": "bold", "color": TEXT_PRIMARY_COLOR},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("需注意成分", ingredients_to_watch, accent_color, item_size="md"),
    ]
    if evidence_note:
        body_contents.append(
            {"type": "text", "text": _limit_text(evidence_note, 100), "wrap": True, "size": "xs", "color": "#8A5A00"}
        )
    body_contents.extend([
        {"type": "separator", "color": "#E0E0E0"},
        _section("原因", reasons, TEXT_SECONDARY_COLOR, item_size="md"),
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "建議", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                {"type": "text", "text": _limit_text(recommendation, 200), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "資料來源", "size": "xs", "color": TEXT_SECONDARY_COLOR},
                {"type": "text", "text": "、".join(sources), "wrap": True, "size": "xs", "color": TEXT_SECONDARY_COLOR},
            ],
        },
    ])

    return _build_bubble(
        header_title="成分風險摘要",
        header_subtitle=risk_label,
        header_color=accent_color,
        body_contents=body_contents,
    )


def build_full_label_flex(view: dict) -> dict:
    """「查看完整標示」卡（Task 8）：使用者明確點擊才顯示，不受 Primary Card
    的精簡字數預算限制，可以完整列出辨識到的成分／用法／警語／過敏原／
    內容量，這裡是使用者自己要求的「完整資訊」，不是主卡預設呈現。
    """
    product_name = view.get("product_name") or "本次查詢的產品"
    ingredients = view.get("ingredients") or ["本次未取得可辨識的成分資料。"]
    usage = view.get("usage")
    warnings = view.get("warnings") or []
    allergen_info = view.get("allergen_info") or []
    net_content = view.get("net_content")

    body_contents: list[dict] = [
        {"type": "text", "text": _limit_text(product_name, 60), "weight": "bold", "size": "lg", "wrap": True, "color": TEXT_PRIMARY_COLOR},
        {"type": "separator", "color": "#E0E0E0"},
        _section("完整辨識成分", ingredients, TEXT_SECONDARY_COLOR, item_size="md"),
    ]
    if usage:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": "用法用量", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                    {"type": "text", "text": _limit_text(usage, 300), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
                ],
            }
        )
    if warnings:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("警語", warnings, "#D93025", item_size="md"))
    if allergen_info:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("過敏原資訊", allergen_info, "#F29900", item_size="md"))
    if net_content:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": f"內容量：{_limit_text(net_content, 60)}", "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR}
        )

    return _build_bubble(
        header_title="完整標示資訊",
        header_subtitle="本次辨識到的完整內容",
        header_color="#5F6368",
        body_contents=body_contents,
    )


# Professor Release A3 Task 7：網頁內容查證主卡「查看產品資料」——與
# build_full_label_flex()（Image 主卡「查看完整標示」）刻意分開，措辭與
# 官方查證狀態說明不同，且本輪不得修改 Image flow。
_URL_PRODUCT_DATA_UNOFFICIAL_NOTE = "以上為網頁內容辨識結果，不代表官方產品登記資料。"
_URL_PRODUCT_DATA_NOT_FOUND_NOTE = "目前未取得相符的官方產品紀錄。"


def build_url_product_data_flex(view: dict) -> dict:
    """網頁內容查證主卡「查看產品資料」postback（Task 7）：顯示網頁辨識到的
    產品／品牌／主要成分（最多 7 項）／使用方式／內容量，並清楚標示這是
    網頁內容辨識結果、不是官方產品登記資料——不得把品牌官網內容顯示成
    TFDA 這類官方查證結果。
    """
    product_name = view.get("product_name") or "本次未能辨識出明確的產品名稱"
    brand_name = view.get("brand_name") or "本次未能辨識出明確的品牌名稱"
    ingredients = view.get("ingredients") or ["本次未取得可辨識的成分資料。"]
    usage = view.get("usage")
    net_content = view.get("net_content")
    official_record_found = bool(view.get("official_record_found"))

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "產品", "size": "xs", "color": "#5F6368"},
                {"type": "text", "text": _limit_text(product_name, 60), "size": "lg", "weight": "bold", "color": TEXT_PRIMARY_COLOR, "wrap": True},
            ],
        },
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "品牌", "size": "xs", "color": "#5F6368"},
                {"type": "text", "text": _limit_text(brand_name, 60), "size": "md", "color": TEXT_PRIMARY_COLOR, "wrap": True},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("主要成分", ingredients, TEXT_SECONDARY_COLOR, item_size="md"),
    ]
    if usage:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": "使用方式", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                    {"type": "text", "text": _limit_text(usage, 300), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
                ],
            }
        )
    if net_content:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": f"內容量：{_limit_text(net_content, 60)}", "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR}
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {"type": "text", "text": _URL_PRODUCT_DATA_UNOFFICIAL_NOTE, "wrap": True, "size": "xs", "color": "#8A5A00"}
    )
    if not official_record_found:
        body_contents.append(
            {"type": "text", "text": _URL_PRODUCT_DATA_NOT_FOUND_NOTE, "wrap": True, "size": "xs", "color": "#5F6368"}
        )

    return _build_bubble(
        header_title="產品資料",
        header_subtitle="網頁內容辨識結果",
        header_color="#5F6368",
        body_contents=body_contents,
    )


def build_insufficient_info_flex(view: dict) -> dict:
    """資料不足卡（Insufficient Information Flex）：只在「完成這次主要分析
    真正必要的資料缺少」時使用（例如延伸成分風險查詢時，前一次分析沒有
    完整成分資料）。不得顯示 low／medium／high 或任何推測性風險結論。
    """
    headline = view.get("headline") or "目前無法完成這項分析"
    missing_reason = view.get("missing_reason") or "目前提供的資訊還不足以完成這項分析。"
    how_to_fix = view.get("how_to_fix") or "請提供更完整的資訊或更清楚的照片，我再為您查詢一次。"
    accent_color = CARD_ACCENT_COLORS["insufficient"]

    body_contents = [
        {"type": "text", "text": _limit_text(headline, 60), "weight": "bold", "size": "lg", "wrap": True, "color": TEXT_PRIMARY_COLOR},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "缺少什麼", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                {"type": "text", "text": _limit_text(missing_reason, 200), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "如何補充", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                {"type": "text", "text": _limit_text(how_to_fix, 200), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
            ],
        },
    ]

    return _build_bubble(
        header_title="資料不足，需要您補充",
        header_subtitle="這項分析目前還無法完成",
        header_color=accent_color,
        body_contents=body_contents,
    )


def build_risk_report_flex(report: dict) -> dict:
    """組出保健食品風險分析報告的 Flex Message。

    版面以長輩閱讀習慣為優先，由上而下依序是：
    1. 親切開場
    2. 一句話結論（emoji 表示風險燈號）
    3. 分析重點摘要（3~5 點，AI 整理出的重點，不是下方內容的截斷版）
    4. 詳細產品資訊：品名／品牌／主要成分／功效／適用族群／注意事項／法規提醒／資料來源
    5. 更多分析細節（其他宣稱、宣稱分析、產品宣稱佐證、交互作用等，供想深入了解的使用者參考）

    畫面上所有文字一律使用繁體中文，資料不足時要有明確的中文提示，不可只顯示 Unknown。

    P0 修正：primary intent 是「這是不是詐騙／這廣告可信嗎」時（report["is_scam_signal"]
    為 True，見 report_agent.py 的 _is_scam_signal()），改組成詐騙／可疑廣告警示卡，
    不使用一般的保健食品風險分析卡版面（避免使用者把「查證疑慮」誤讀成一般產品分析）。
    """
    if report.get("is_scam_signal"):
        return _build_scam_warning_flex(report)

    # Professor Release A2 Task 9／10：URL（網頁／連結）輸入的預設使用者
    # 需求不是「這個產品安不安全」，而是「這個頁面是否有需要特別查證的地方，
    # 下一步該做什麼」，用完全不同、更精簡的主卡（不與文字／圖片／語音共用
    # 這張大卡，避免真實 LINE 卡片過長；也避免文字／圖片／語音既有版面與
    # 既有測試受影響）。
    if report.get("input_type") == "link":
        return _build_url_claim_flex(report)

    risk_level = report.get("risk_level", "unknown")
    style = _risk_style(risk_level)
    input_label = _input_type_label(report.get("input_type", "unknown"))

    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次資訊不足，暫時無法判斷是否適合食用。"
    key_points = _limited_items(report.get("key_points", []), 5, "本次分析未能整理出明確的重點。")

    product_name = report.get("product_name") or "本次未能辨識出明確的產品名稱"
    brand_name = report.get("brand_name") or "本次未能辨識出明確的品牌名稱"
    net_content = report.get("net_content") or "本次未能辨識出明確的內容量／淨重"
    usage = report.get("usage") or "本次未能辨識出明確的使用方式說明"
    missing_fields_note = report.get("missing_fields_note")

    active_ingredients = _limited_items(report.get("active_ingredients", []), 6, "本次未能辨識出明確的主要成分。")
    claimed_effects = _limited_items(report.get("claimed_effects", []), 5, "本次未能辨識出明確的功效宣稱。")
    target_groups = _limited_items(report.get("target_groups", []), 4, "本次未標示明確的適用族群。")
    precautions = _limited_items(report.get("precautions", []), 4, "本次未標示明確的注意事項，如有特殊體質請自行留意。")
    regulation_notice = report.get("regulation_notice") or "本結果僅為 AI 初步篩檢，不代表官方法規判定，如有疑慮請洽衛生福利部食品藥物管理署查證。"
    source_note = report.get("source_note") or "本報告為 AI 輔助判讀之初步結果，非官方資料庫查證結果。"

    main_claims = _limited_items(report.get("main_claims", []), 3, "本次輸入內容中未擷取到明確的健康或功效宣稱文字。")
    other_claims = _limited_items(report.get("other_claims", []), 5, "除主要宣稱外，未偵測到其他宣稱內容。")
    endorsement_claims = _limited_items(
        report.get("endorsement_claims", []), 5, "本次輸入內容中未偵測到產品認證、機構背書或研究佐證等相關文字。"
    )
    risk_signals = _limited_items(report.get("risk_signals", []), 4, "本次擷取到的內容中，未偵測到明顯的宣稱風險特徵。")
    claim_analysis_lines = report.get("claim_analysis") or ["由於未擷取到明確的宣稱文字，本次無法針對宣稱內容進行分析。"]
    risk_reason = report.get("risk_reason") or "目前擷取到的資訊不足以判定明確的風險成因。"
    suggestion = report.get("suggestion") or "本分析結果僅供參考，不能作為醫療建議，重要決策請諮詢專業人士。"

    interaction_warnings = report.get("interaction_warnings", []) or []
    knowledge_disclaimer = report.get("knowledge_disclaimer") or ""

    # 1+2+3：親切開場、一句話結論、重點摘要——一開始就讓長輩掌握「能不能吃」，不用先看產品資訊。
    body_contents = _build_summary_intro(
        report, style["color"], style["background"], extra_line=f"輸入方式：{input_label}"
    )

    if missing_fields_note:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#FFF4E5",
                "contents": [
                    {"type": "text", "text": _limit_text(missing_fields_note, 200), "wrap": True, "size": "md", "color": "#8A5A00", "weight": "bold"},
                ],
            }
        )

    # 詳細產品資訊——依序：品牌／品名／成分／功效／適用族群／注意事項／法規提醒／資料來源。
    # 若本次沒有找到明確商品（product_identified=False），不可以硬塞一堆
    # 「本次未能辨識出...」的品牌/品名/成分欄位，改顯示單一明確提示，
    # 直接說明接下來是針對宣稱內容分析，不是在講某個具體產品。
    product_identified = report.get("product_identified", True)
    # 這張卡服務 general／claim_analysis_query（含純成分／搭配類問題），不是
    # 產品查證意圖，預設文案不得要求補充品牌／產品名稱或照片（見 Task E）。
    no_product_message = report.get("no_product_message") or "本次未提供特定產品資料，因此僅針對您詢問的成分或搭配資訊進行分析。"
    database_incomplete_note = report.get("database_incomplete_note")

    body_contents.append({"type": "text", "text": "📦 詳細產品資訊", "weight": "bold", "size": "md", "color": "#202124"})

    if product_identified:
        if database_incomplete_note:
            body_contents.append(
                {
                    "type": "box",
                    "layout": "vertical",
                    "paddingAll": "12px",
                    "cornerRadius": "8px",
                    "backgroundColor": "#FFF4E5",
                    "contents": [
                        {"type": "text", "text": _limit_text(database_incomplete_note, 100), "wrap": True, "size": "md", "weight": "bold", "color": "#8A5A00"},
                    ],
                }
            )
        body_contents.extend(
            [
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "md",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "xs",
                            "contents": [
                                {"type": "text", "text": "品牌", "size": "xs", "color": "#5F6368"},
                                {"type": "text", "text": _limit_text(brand_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
                            ],
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "xs",
                            "contents": [
                                {"type": "text", "text": "品名", "size": "xs", "color": "#5F6368"},
                                {"type": "text", "text": _limit_text(product_name, 60), "size": "xl", "weight": "bold", "color": "#202124", "wrap": True},
                            ],
                        },
                    ],
                },
                _section("成分", active_ingredients, "#188038", item_size="lg"),
                _section("功效", claimed_effects, "#F29900", item_size="lg"),
                _section("適用族群", target_groups, "#1A73E8", item_size="lg"),
                _section("注意事項", precautions, "#D93025", item_size="lg"),
            ]
        )
    else:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#F1F3F4",
                "contents": [
                    {"type": "text", "text": _limit_text(no_product_message, 100), "wrap": True, "size": "lg", "weight": "bold", "color": "#3C4043"},
                ],
            }
        )

    body_contents.extend(
        [
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "法規提醒", "weight": "bold", "size": "md", "color": "#D93025"},
                    {"type": "text", "text": _limit_text(regulation_notice, 260), "wrap": True, "size": "lg", "color": "#3C4043"},
                ],
            },
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": "資料來源", "weight": "bold", "size": "md", "color": "#202124"},
                    {"type": "text", "text": _limit_text(source_note, 420), "wrap": True, "size": "md", "color": "#5F6368"},
                ],
            },
        ]
    )

    # 更多分析細節——給想深入了解的使用者，放在核心資訊之後。
    body_contents.extend([_thick_divider(), {"type": "text", "text": "🔎 更多分析細節", "weight": "bold", "size": "md", "color": "#202124"}])

    # 內容量／使用方式一樣是產品專屬欄位，沒找到商品就不要顯示，避免又是一堆「本次未能辨識出」。
    if product_identified:
        body_contents.extend(
            [
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "text": "內容量／淨重", "size": "xs", "color": "#5F6368"},
                        {"type": "text", "text": _limit_text(net_content, 60), "size": "md", "color": "#202124", "wrap": True},
                    ],
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "text": "使用方式", "size": "xs", "color": "#5F6368"},
                        {"type": "text", "text": _limit_text(usage, 120), "size": "md", "color": "#202124", "wrap": True},
                    ],
                },
            ]
        )

    body_contents.extend(
        [
            _section("主要宣稱", main_claims, style["color"], item_size="md", title_size="sm"),
            _section("其他宣稱", other_claims, "#5F6368", item_size="md", title_size="sm"),
            _section("產品宣稱／佐證資料", endorsement_claims, "#1A73E8", item_size="md", title_size="sm"),
            _section("可能風險", risk_signals, style["color"], item_size="md", title_size="sm"),
        ]
    )

    # P0 修正（Task D）：is_interaction_driven 為 True 時（這次的風險是交互作用
    # 資料驅動，使用者根本沒有提供廣告或功效宣稱），不得顯示「宣稱分析」這個
    # 區塊——即使 claim_analysis_lines 只是 fallback 的「未擷取到明確宣稱」
    # 文字，區塊標題本身仍會讓人誤以為系統在分析某種宣稱內容。
    if not report.get("is_interaction_driven"):
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "md",
                "contents": [
                    {"type": "text", "text": "宣稱分析", "weight": "bold", "size": "sm", "color": "#202124"},
                    *[
                        {"type": "text", "text": line, "wrap": True, "size": "md", "color": "#3C4043"}
                        for line in claim_analysis_lines
                    ],
                ],
            }
        )

    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "判定原因", "weight": "bold", "size": "sm", "color": "#202124"},
                {"type": "text", "text": _limit_text(risk_reason, 260), "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    interaction_context_box = _build_interaction_context_box(report)
    if interaction_context_box:
        body_contents.append(interaction_context_box)
    elif interaction_warnings:
        body_contents.append(_build_interaction_section(interaction_warnings))
    elif knowledge_disclaimer:
        body_contents.append(
            {"type": "text", "text": _limit_text(knowledge_disclaimer, 200), "wrap": True, "size": "md", "color": "#5F6368"}
        )

    profile_alert_box = _build_profile_alert_box(report)
    if profile_alert_box:
        body_contents.append(profile_alert_box)

    body_contents.extend(
        [
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "建議事項", "weight": "bold", "size": "sm", "color": "#202124"},
                    {"type": "text", "text": _limit_text(suggestion, 260), "wrap": True, "size": "md", "color": "#3C4043"},
                ],
            },
        ]
    )

    flex_content = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "sm",
            "backgroundColor": style["color"],
            "contents": [
                {
                    "type": "text",
                    "text": "保健食品風險分析報告",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#FFFFFF",
                    "wrap": True,
                },
                {
                    "type": "text",
                    "text": "AI 智慧風險分析結果",
                    "size": "sm",
                    "color": "#FFFFFF",
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "lg",
            "contents": body_contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "backgroundColor": "#F8F9FA",
            "contents": [
                {
                    "type": "text",
                    "text": "僅供參考，非醫療建議，重要決策請諮詢專業人士。",
                    "wrap": True,
                    "size": "sm",
                    "color": "#5F6368",
                }
            ],
        },
    }

    banner = "=" * 26
    print(
        f"\n{banner}\n【Flex Card】\n{banner}\n"
        f"最後輸出的內容摘要：\n"
        f"結論={conclusion_emoji} {conclusion_text}\n"
        f"本次重點={key_points}\n"
        f"產品名稱={product_name!r}, 品牌={brand_name!r}\n"
        f"主要成分數={len(active_ingredients)}, 功效數={len(claimed_effects)}, "
        f"適用族群數={len(target_groups)}, 注意事項數={len(precautions)}, "
        f"交互作用警示數={len(interaction_warnings)}\n"
    )

    return flex_content


# ---------------------------------------------------------------------------
# A2 Task 9／10：URL（網頁／連結）內容查證主卡
# ---------------------------------------------------------------------------

def _build_url_claim_flex(report: dict) -> dict:
    """True Compact 網頁內容查證主卡（對應「網頁內容查證」Primary Card
    mockup）。只保留「一句話結論」「辨識到的品牌／產品」「最需要留意的
    宣稱（最多3項）」「一句建議」＋按鈕，不呼叫 _build_summary_intro()、
    不顯示完整宣稱清單／完整文獻列表／完整使用族群／完整成分／長篇法規
    提醒——這些延伸資訊改用「查看詳細分析」／「查看產品資料」postback。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "這個頁面目前沒有足夠內容可供查證。"
    product_identified = report.get("product_identified", False)
    product_name = report.get("product_name") or ""
    brand_name = report.get("brand_name") or ""
    main_claims = [c for c in (report.get("main_claims") or []) if c][:3]
    risk_level = report.get("risk_level", "unknown")
    accent_color = {"high": "#D93025", "medium": "#F29900", "low": "#F9AB00"}.get(risk_level, "#5F6368")
    background_color = {"high": "#FCE8E6", "medium": "#FFF4E5", "low": "#FFF8E1"}.get(risk_level, "#F1F3F4")

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text",
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": accent_color,
                },
            ],
        },
    ]

    if product_identified and (product_name or brand_name):
        identity_text = "｜".join(_limit_text(name, 40) for name in (brand_name, product_name) if name)
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": f"辨識到：{identity_text}", "wrap": True, "size": "md", "weight": "bold", "color": "#202124"}
        )

    if main_claims:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("最需要留意", [_limit_text(c, 40) for c in main_claims], accent_color))

    recommendation = (
        "不要只依廣告頁內容決定購買或使用，可再確認產品登記與宣稱來源。"
        if main_claims
        else "如需確認正確性，建議至品牌官方網站或衛生福利部食品藥物管理署（TFDA）查詢。"
    )
    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "建議", "weight": "bold", "size": "sm", "color": "#188038"},
                {"type": "text", "text": _limit_text(recommendation, 150), "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    return _build_bubble(
        header_title="網頁內容查證",
        header_subtitle="AI 網頁內容查證摘要",
        header_color=accent_color,
        body_contents=body_contents,
        footer_buttons=_url_claim_buttons(report.get("analysis_id")),
    )


def _url_claim_buttons(analysis_id: str | None) -> list[dict] | None:
    """網頁內容查證主卡專用的三顆延伸查詢按鈕：「查看產品資料」／「查看成分
    風險」／「查看詳細分析」，沿用同一套 analysis_id／owner／TTL 驗證機制，
    不建立新的暫存資料結構。

    Professor Release A3 Task 7：「查看產品資料」改用專屬的
    view_product_data（build_url_product_data_flex()），不再重用
    view_full_label——後者是 Image 主卡「查看完整標示」專用（本輪不得修改
    Image flow），且不會顯示品牌／官方查證狀態說明，直接沿用會導致 URL
    情境顯示錯誤（真實案例：明明語意萃取已取得成分，卻顯示「本次未能
    辨識出明確的主要成分」）。

    Professor Release A3.1 Task 11：改成「查看產品資料／查看成分風險／查看
    詳細分析」三顆（拿掉「查看資料來源」，URL 情境的 source_summary 本來就
    只是一句通用文字，價值不如「查看成分風險」——成分風險 postback
    （analyze_ingredient_risk）沿用同一套 Analysis Context 既有機制，讀的是
    _create_url_claim_analysis_context() 已經存的 ingredient_evidence
    （Task 9：與 target-product ingredients 同一份已過濾的成分，不會把
    carousel 廣告區其他產品的成分一併分析進去）。
    """
    if not analysis_id:
        return None
    return [
        _postback_button(
            "查看產品資料",
            f"action=view_product_data&analysis_id={analysis_id}",
            style="primary",
        ),
        _postback_button(
            "查看成分風險",
            f"action=analyze_ingredient_risk&analysis_id={analysis_id}",
            style="secondary",
        ),
        _postback_button(
            "查看詳細分析",
            f"action=view_detailed_analysis&analysis_id={analysis_id}",
            style="secondary",
        ),
    ]


def build_url_detailed_analysis_flex(view: dict) -> dict:
    """Task 12／A3.2 Task 9：「查看詳細分析」postback 顯示的完整（但仍有
    上限）內容，使用者明確點擊才會看到，不受主卡字數預算限制。

    分兩區，不得混在一起顯示：
    A.「目前產品宣稱」：target_scoped_claims（這次查詢產品自己的宣稱）。
    B.「頁面其他宣傳元素」（可選，最多 3 項）：page_context_claims，同一
       網頁其他區域的宣傳內容，附上明確聲明「未確認是針對目前產品」。
    """
    claims = view.get("claims") or ["本次輸入內容中未擷取到明確的健康或功效宣稱文字。"]
    evidence = view.get("evidence") or []
    other_risks = view.get("other_risks") or []
    overflow_count = view.get("overflow_count") or 0
    page_context_items = view.get("page_context_items") or []
    page_context_disclaimer = view.get("page_context_disclaimer")

    body_contents: list[dict] = [
        {"type": "text", "text": "目前產品宣稱", "weight": "bold", "size": "sm", "color": "#202124"},
        _section("宣稱內容", claims, "#F29900", item_size="md"),
    ]
    if evidence:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("認證／背書／佐證資料", evidence, "#1A73E8", item_size="md"))
    if other_risks:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("其他可能風險", other_risks, "#D93025", item_size="md"))
    if overflow_count:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": f"另有 {overflow_count} 項內容已分析，此處僅列出較重要項目。", "wrap": True, "size": "xs", "color": "#5F6368"}
        )

    regulation_notice = view.get("regulation_notice")
    if regulation_notice:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append({"type": "text", "text": _limit_text(regulation_notice, 260), "wrap": True, "size": "xs", "color": "#5F6368"})

    if page_context_items:
        body_contents.append(_thick_divider())
        body_contents.append({"type": "text", "text": "頁面其他宣傳元素", "weight": "bold", "size": "sm", "color": "#5F6368"})
        if page_context_disclaimer:
            body_contents.append(
                {"type": "text", "text": page_context_disclaimer, "wrap": True, "size": "xs", "color": "#8A5A00"}
            )
        body_contents.append(_section("其他區域內容", page_context_items, "#5F6368", item_size="sm"))

    return _build_bubble(
        header_title="網頁內容詳細分析",
        header_subtitle="完整分析內容",
        header_color="#F29900",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# A. 產品查詢卡
# ---------------------------------------------------------------------------

def build_product_query_flex(report: dict) -> dict:
    """A2 Task 7：True Compact 產品辨識主卡（對應「產品辨識」Primary Card
    mockup）。只保留「一句話結論」「本次辨識（品牌＋主要成分，最多3個，
    重要警語最多1個）」「一句建議」＋按鈕，不再呼叫 _build_summary_intro()
    （會多出 AI 分析摘要／本次重點／呷安心建議，是真實 LINE 卡片過長的根因
    之一）；相關產品／相關品牌／完整資料來源這類延伸資訊改成透過「查看完整
    標示」／「查看資料來源」postback 顯示，不放在主卡。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次分析未能得出明確結論。"
    product_identified = report.get("product_identified", True)
    no_product_message = report.get("no_product_message") or "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。"
    accent_color = "#1A73E8" if product_identified else "#5F6368"
    background_color = "#E8F0FE" if product_identified else "#F1F3F4"

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text",
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": accent_color,
                },
            ],
        },
    ]

    if not product_identified:
        body_contents.append(
            {"type": "text", "text": _limit_text(no_product_message, 100), "wrap": True, "size": "md", "color": "#3C4043"}
        )
    else:
        recognition_items = [f"品牌：{_limit_text(report.get('brand_name') or '本次未能辨識出明確的品牌名稱', 40)}"]
        top_ingredients = report.get("top_ingredients") or []
        if top_ingredients:
            recognition_items.append(
                "主要成分：" + "、".join(_limit_text(name, 20) for name in top_ingredients[:3])
            )
        top_warning = (report.get("top_warnings") or [None])[0]
        if top_warning:
            recognition_items.append(f"注意：{_limit_text(top_warning, 60)}")

        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("本次辨識", recognition_items, accent_color))

        recommendation = (report.get("recommendations") or ["想知道這些成分是否需要注意，可查看成分風險。"])[0]
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": "建議", "weight": "bold", "size": "sm", "color": "#188038"},
                    {"type": "text", "text": _limit_text(recommendation, 150), "wrap": True, "size": "md", "color": "#3C4043"},
                ],
            }
        )

    footer_buttons = (
        _product_verification_buttons(report.get("analysis_id"))
        if product_identified
        else _extension_query_buttons(report.get("analysis_id"))
    )

    return _build_bubble(
        header_title="產品辨識",
        header_subtitle="AI 產品辨識摘要",
        header_color=accent_color,
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


# ---------------------------------------------------------------------------
# B. 登記／合法性查詢卡
# ---------------------------------------------------------------------------

def _registration_section(title: str, body: str, text_color: str = "#3C4043", text_size: str = "sm") -> dict:
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": title, "weight": "bold", "size": "md", "color": "#202124"},
            {"type": "text", "text": body, "wrap": True, "size": text_size, "color": text_color},
        ],
    }


def build_registration_flex(report: dict) -> dict:
    """健康食品許可證查詢卡：只顯示「查詢結果」「查詢範圍」「建議下一步」
    「資料來源」四個固定區塊，字號／製造商區塊只在使用者實際輸入／資料庫確實
    查到對應資料時才顯示。conclusion_text 只會在「查詢結果」出現一次，不會被
    複製進其他區塊。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次查詢狀態未知。"
    result_detail = report.get("result_detail")
    query_scope_note = report.get("query_scope_note") or (
        "本結果僅確認健康食品許可證紀錄，不等同判定一般食品是否合法。"
    )
    next_step_note = report.get("next_step_note")
    source_detail_note = report.get("source_detail_note") or ""
    detected_license = report.get("detected_license_text")
    has_manufacturer_info = report.get("has_manufacturer_info", False)
    verification_available = report.get("verification_available", False)

    status_color = "#188038" if verification_available else "#F29900"

    result_contents = [
        {"type": "text", "text": f"{conclusion_emoji} {conclusion_text}", "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
    ]
    if result_detail:
        # result_detail 現在可能是多行文字（查到的產品／申請商／健康食品
        # 許可證／驗證來源，見規則「registration_query 卡片必須顯示命中
        # 身分」），限制長度放寬避免被截斷。
        result_contents.append({"type": "text", "text": _limit_text(result_detail, 400), "wrap": True, "size": "md", "color": "#3C4043"})

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#FFF4E5" if not verification_available else "#E6F4EA",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                *result_contents,
            ],
        },
    ]

    # 字號區塊：只有使用者實際輸入字號時才顯示。
    if detected_license:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#F1F3F4",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": "偵測到的字號文字", "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": _limit_text(detected_license, 80), "size": "md", "weight": "bold", "color": "#202124", "wrap": True},
                ],
            }
        )

    # 製造商區塊：製造商與地址皆無資料時，整個隱藏。
    if has_manufacturer_info:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section(
                "製造商資訊",
                [report.get("manufacturer", "未提供"), report.get("manufacturer_address", "未提供")],
                "#5F6368",
            )
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(_registration_section("查詢範圍", query_scope_note))

    if next_step_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_registration_section("建議下一步", _limit_text(next_step_note, 300)))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        _registration_section("資料來源", _limit_text(source_detail_note, 300), text_color="#5F6368", text_size="xs")
    )

    return _build_bubble(
        header_title="健康食品許可證查詢",
        # 副標題避免過長被截斷，縮短為固定格式。
        header_subtitle="公開資料查詢結果｜非政府官方服務",
        header_color=status_color,
        body_contents=body_contents,
        footer_buttons=_extension_query_buttons(report.get("analysis_id")),
    )


# ---------------------------------------------------------------------------
# C. 成分／功效查詢卡
# ---------------------------------------------------------------------------

CANDIDATE_SOURCE_LABELS = {
    "supabase": "Supabase 產品資料庫",
    "neo4j": "Neo4j 產品知識圖譜",
    "tfda": "TFDA 官方開放資料",
}

# 與 report_agent.py 的 INGREDIENT_QUERY_NO_VERIFIED_INGREDIENTS_MESSAGE 保持一致：
# verified_ingredients 為空時，「成分列表」只顯示這一句固定訊息。
INGREDIENT_QUERY_NO_VERIFIED_INGREDIENTS_MESSAGE = "目前未取得可驗證的成分資料。"


def _build_candidate_confirmation_ingredient_flex(report: dict) -> dict:
    """同品牌近似產品候選（confirmation_required）：只顯示候選品名／申請商／
    資料來源，以及確認前的提示文字，不可以顯示成分、功效或用法等資訊。
    """
    body_contents = _build_summary_intro(report, "#F29900", "#FFF4E5")
    body_contents.append({"type": "text", "text": "找到可能相符的產品", "weight": "bold", "size": "md", "color": "#202124"})

    for candidate in (report.get("candidate_products") or [])[:3]:
        name = candidate.get("name") or "未提供品名"
        brand_or_applicant = candidate.get("brand_or_applicant") or "未提供申請商"
        source = candidate.get("source")
        stable_id = candidate.get("stable_id") or ""
        source_label = CANDIDATE_SOURCE_LABELS.get(source, source or "未知來源")
        permit_number = candidate.get("health_food_permit_number")

        # 規則：每筆候選新增簡短資料狀態。
        #
        # 健康食品許可證：候選階段從未對 TFDA 做過官方核對（那是確認產品後
        # 才會發生的事），只要這筆候選本身沒有有效字號，就只能誠實顯示
        # 「目前未取得」，不可以顯示「未查到」——「未查到」意味著已經實際
        # 完成官方查詢且確認沒有，候選階段從未做過這個查詢動作。
        #
        # 成分資料：candidate_products 目前的資料結構（find_similar_by_brand()
        # 回傳的輕量候選，只有 name／brand_or_applicant／source／stable_id）
        # 本來就不攜帶 ingredients，這不代表資料庫沒有成分，只代表候選階段
        # 還沒有查過。因此固定顯示「確認產品後查詢」，讓使用者知道點擊
        # 「確認此產品」後才會實際查詢成分；只有候選物件未來真的帶有明確、
        # 可驗證的 ingredient_availability 欄位時，才可以改顯示「已收錄」／
        # 「目前未收錄」，不得單純用「有沒有 ingredients 這個 key」推論。
        ingredient_availability = candidate.get("ingredient_availability")
        if ingredient_availability is True:
            ingredient_status_text = "成分資料：已收錄"
        elif ingredient_availability is False:
            ingredient_status_text = "成分資料：目前未收錄"
        else:
            ingredient_status_text = "成分資料：確認產品後查詢"

        candidate_texts = [
            {"type": "text", "text": _limit_text(name, 60), "size": "md", "weight": "bold", "color": "#202124", "wrap": True},
            {"type": "text", "text": f"申請商：{_limit_text(brand_or_applicant, 60)}", "size": "sm", "color": "#5F6368", "wrap": True},
            {
                "type": "text",
                "text": f"健康食品許可證：{permit_number}" if permit_number else "健康食品許可證：目前未取得",
                "size": "sm",
                "color": "#5F6368",
                "wrap": True,
            },
            {
                "type": "text",
                "text": ingredient_status_text,
                "size": "sm",
                "color": "#5F6368",
                "wrap": True,
            },
        ]
        candidate_texts.append({"type": "text", "text": f"資料來源：{source_label}", "size": "xs", "color": "#5F6368"})

        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#F1F3F4",
                "spacing": "xs",
                "contents": candidate_texts,
            }
        )
        if stable_id:
            # postback data 必須帶 stable_id，不可以只帶品名，否則使用者確認後
            # 無法精確取得同一產品（品名可能有多筆相似或重複）。
            body_contents.append(
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "action": {
                        "type": "postback",
                        "label": "確認此產品",
                        "data": f"action=confirm_ingredient_product&stable_id={stable_id}",
                        "displayText": f"確認：{_limit_text(name, 30)}",
                    },
                }
            )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "text",
            "text": "請確認完整品名或提供包裝照片",
            "wrap": True,
            "size": "md",
            "weight": "bold",
            "color": "#8A5A00",
        }
    )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle="需要您確認產品",
        header_color="#F29900",
        body_contents=body_contents,
    )


def _build_generic_ingredient_flex(report: dict) -> dict:
    """成分／功效查詢卡狀態 G／H（一般保健品／成分類別查詢，例如「魚油有
    哪些注意事項」「葉黃素有什麼作用」）：不要求品牌／產品名稱，顯示
    「查詢成分：{ingredient_name}」，不得顯示「您輸入的產品名稱」或
    「本次未能辨識出明確的產品名稱」這類暗示使用者在問特定產品的文字。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "目前資料不足。"
    ingredient_name = report.get("ingredient_name") or "本次查詢的成分"
    ai_summary = report.get("ai_summary") or ""
    key_points = _limited_items(report.get("key_points", []), 5, "本次分析未能整理出明確的重點。")
    recommendations = _limited_items(
        report.get("recommendations", []), 3, "如有疑慮，建議諮詢醫師或藥師。"
    )
    source_note = report.get("note") or ""

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#F1F3F4",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                {
                    "type": "text",
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": "#202124",
                },
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "查詢成分", "size": "xs", "color": "#5F6368"},
                {"type": "text", "text": _limit_text(ingredient_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
            ],
        },
    ]

    if ai_summary:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": _limit_text(ai_summary, 260), "wrap": True, "size": "md", "color": "#3C4043"}
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(_section("一般注意事項", key_points, "#188038"))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    next_step_text = "\n".join(_limit_text(str(item), 200) for item in recommendations)
    body_contents.append(_registration_section("建議事項", next_step_text))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        _registration_section("資料來源", _limit_text(source_note, 300), text_color="#5F6368", text_size="xs")
    )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle=f"一般保健品查詢：{_limit_text(ingredient_name, 20)}",
        header_color="#188038",
        body_contents=body_contents,
    )


def _build_ingredient_not_found_flex(report: dict) -> dict:
    """成分／功效查詢卡狀態 D（not_found，product_retrieval_status 不為
    found、也不是 confirmation_required）：只保留「查詢結果」「您輸入的
    產品名稱」「使用者提及成分」（有值才顯示）「建議下一步」「資料來源」
    五個區塊。

    不顯示 AI 分析摘要、本次重點、成分列表、官方核准保健功效、成分的一般
    作用、其他配方成分、使用方式、警語、健康食品許可證——這些都暗示已經
    對某個確認過身分的產品整理出資訊，但狀態 D 代表資料來源根本查無這項
    產品，顯示這些區塊只會製造語意矛盾（例如同時出現「查無可驗證成分」與
    一份看起來完整的成分清單）。product_name 一律標示為「您輸入的產品
    名稱」，不得標示為官方已驗證產品。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "目前查不到這項產品的可驗證成分資料。"
    product_name = report.get("product_name") or "本次未能辨識出明確的產品名稱"
    user_mentioned_ingredients_note = report.get("user_mentioned_ingredients_note")
    # 規則十五／十六：下一步建議依輸入情境判斷，可能有多個選項（例如純文字
    # 情境同時提供品名／許可證字號／資料來源／選擇性照片），不得只取第一項
    # 而遺漏其他選項，也不得只剩「請拍攝包裝背面」這個預設文字。
    recommendations = report.get("recommendations") or [
        "您可以提供更完整的產品名稱、許可證字號或產品資料來源，讓系統進一步確認。"
    ]
    source_note = report.get("note") or ""

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#F1F3F4",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                {
                    "type": "text",
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": "#202124",
                },
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "您輸入的產品名稱", "size": "xs", "color": "#5F6368"},
                {"type": "text", "text": _limit_text(product_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
            ],
        },
    ]

    if user_mentioned_ingredients_note:
        # 使用者提及的成分只是從輸入內容萃取，尚未經 Supabase／Neo4j／TFDA
        # 驗證，不可以混進成分區塊，也不可以進入 verified_ingredients／
        # active_ingredients／主要營養機能成分／官方核准功效／成分一般作用。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "text",
                "text": _limit_text(user_mentioned_ingredients_note, 200),
                "wrap": True,
                "size": "sm",
                "color": "#8A5A00",
            }
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    next_step_text = "\n".join(_limit_text(str(item), 200) for item in recommendations)
    body_contents.append(_registration_section("建議下一步", next_step_text))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        _registration_section("資料來源", _limit_text(source_note, 300), text_color="#5F6368", text_size="xs")
    )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle="目前查不到可驗證的產品資料",
        header_color="#188038",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# Phase 2：effect_query（功效查詢）專用 Flex。
#
# 「主要作用」必須排在一般注意事項／建議事項／資料說明之前（見 Phase 2
# Task 7／9：Effect 是主答案，Interaction 只是補充，第一屏就要看得到作用，
# 不得讓使用者讀完注意事項才知道作用是什麼）。刻意獨立於 build_ingredient_flex()
# （該卡是 ingredient_query／usage_query／general_knowledge_query 共用的
# 「注意事項優先」呈現，本輪不改動）。
# ---------------------------------------------------------------------------


def _effect_caution_section(cautions: list[dict]) -> dict:
    contents = [{"type": "text", "text": "注意事項", "weight": "bold", "size": "md", "color": "#202124"}]
    for item in cautions[:3]:
        subject = _limit_text(item.get("subject", ""), 40)
        object_ = _limit_text(item.get("object", ""), 40)
        severity = item.get("severity", "unknown")
        contents.append(
            {
                "type": "text",
                "text": f"{subject} × {object_}（嚴重程度：{_severity_label(severity)}）",
                "wrap": True,
                "size": "sm",
                "color": "#3C4043",
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "xs", "contents": contents}


def build_effect_flex(report: dict) -> dict:
    """成分／功效查詢卡（effect_query 專用）：Effect-first，資訊順序固定為
    查詢結果／查詢成分 → 主要作用 → （選擇性）注意事項 → 資料說明 → 資料來源。
    """
    conclusion_text = report.get("conclusion_text") or "本次查詢狀態未知。"
    query_ingredient = report.get("query_ingredient")
    matched_ingredient_name = report.get("matched_ingredient_name")
    effects = report.get("effects") or []
    not_found_note = report.get("not_found_note")
    scope_note = report.get("scope_note")
    source_note = report.get("source_note")
    supplementary_cautions = report.get("supplementary_cautions") or []

    found = bool(effects)
    header_color = "#188038" if found else "#8B8580"

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#E6F4EA" if found else "#F1F3F4",
            "spacing": "sm",
            "contents": [
                {"type": "text", "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                {"type": "text", "text": conclusion_text, "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
                {
                    "type": "text",
                    "text": f"查詢成分：{query_ingredient or matched_ingredient_name or '未提供'}",
                    "wrap": True,
                    "size": "sm",
                    "color": "#3C4043",
                },
            ],
        }
    ]

    # 主要作用：必須排在注意事項／建議事項／資料說明之前，第一屏就要看得到。
    # Answer-First, Compact UX Patch Task D：主卡最多顯示 3 個重點，完整清單
    # 仍保留在 report["effects"]／backend，不從資料裡刪除。
    if found:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("主要作用", [_limit_text(name, 60) for name in effects[:3]], "#188038"))
    elif not_found_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_registration_section("補充說明", not_found_note, text_color="#5F6368"))

    if supplementary_cautions:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_effect_caution_section(supplementary_cautions))

    if scope_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _registration_section("資料說明", scope_note, text_color="#5F6368", text_size="xs")
        )

    if source_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _registration_section("資料來源", source_note, text_color="#5F6368", text_size="xs")
        )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle="系統知識庫成分作用資訊",
        header_color=header_color,
        body_contents=body_contents,
    )


def build_ingredient_flex(report: dict) -> dict:
    """成分查詢卡。

    這張卡服務 ingredient_query（成分查詢）、usage_query（用法查詢）、
    general_knowledge_query（一般知識問答）。effect_query（功效查詢）自
    Phase 2 起改用獨立的 build_effect_flex()（Effect-first，不是這張卡的
    「注意事項優先」呈現），見上方 build_effect_flex()。
    需先顯示「品牌＋產品」，讓使用者確認這是哪個產品的資訊
    （例如「大研生醫 德國頂級魚油 成分有哪些？」），再顯示使用方式與成分內容。
    """
    if report.get("match_status") == "confirmation_required":
        return _build_candidate_confirmation_ingredient_flex(report)

    if report.get("query_mode") == "generic_ingredient":
        # P0 修正：一般保健品／成分類別查詢（狀態 G／H），不要求品牌／產品
        # 名稱，使用專屬版面，不得落入下面「product_retrieval_status != found」
        # 的產品未找到版面（那個版面固定顯示「您輸入的產品名稱」，語意上
        # 不適用於「使用者根本沒有在問特定產品」的情況）。
        return _build_generic_ingredient_flex(report)

    if report.get("product_retrieval_status") != "found":
        # 狀態 D：product_retrieval_stage 不為 found，且不是
        # confirmation_required（已在上面提早回傳），即使 AI 從使用者句子
        # 抽出品牌或產品名稱，也一律使用專屬的精簡版面。
        return _build_ingredient_not_found_flex(report)

    product_name = report.get("product_name") or "本次未能辨識出明確的產品名稱"
    # 品牌／申請商分開處理（不得把 applicant/company 自動當作品牌）：
    # report_agent.py 已經判斷過可信度，這裡只負責顯示，brand_name／
    # applicant_name 任一個沒有值就不顯示對應那一行，不使用預設空值文字。
    brand_name = report.get("brand_name")
    applicant_name = report.get("applicant_name")
    # 只有精確查到的產品（product_retrieval_status == "found"）才算官方已驗證
    # 商品；其餘情況（查無、只是使用者輸入／AI 辨識猜測）都必須明確標示是
    # 「您輸入的產品名稱」，不可以呈現成官方已驗證產品。
    is_verified_match = report.get("product_retrieval_status") == "found"
    product_label = "產品" if is_verified_match else "您輸入的產品名稱"

    primary_nutrient_items = report.get("primary_nutrient_items") or []
    other_formulation_items = report.get("other_formulation_items") or []
    unclassified_ingredient_items = report.get("unclassified_ingredient_items") or []
    has_any_ingredient_item = bool(
        primary_nutrient_items or other_formulation_items or unclassified_ingredient_items
    )

    # 宣稱功效／警語／使用方式：沒有已驗證資料時，整個區塊隱藏，不顯示
    # 「本次未能辨識出...」這類預設空值文字。
    raw_claimed_effects = report.get("claimed_effects") or []
    raw_warnings = report.get("warnings") or []
    # 官方核准保健功效類別（approved_health_claim_categories）與官方核准宣稱
    # 完整原文（approved_health_claim_text）必須分開顯示，不得合併成一個欄位、
    # 也不得由 AI 互相擴寫。
    approved_health_claim_categories = report.get("approved_health_claim_categories") or []
    approved_health_claim_text = report.get("approved_health_claim_text") or ""
    ingredient_general_descriptions = report.get("ingredient_general_descriptions") or []
    # 狀態 F（exact_found_with_official_related_components）：TFDA／Neo4j
    # 精確身分成分補查找到的官方保健功效相關成分，跟一般成分列表
    # （ingredient_items）是不同概念，不得混在同一個區塊，也不得稱為
    # 「完整成分」「完整原料表」「完整配方」「全部成分」。
    official_component_items = report.get("official_component_items") or []
    usage = report.get("usage") or ""
    database_incomplete_note = report.get("database_incomplete_note")
    user_mentioned_ingredients_note = report.get("user_mentioned_ingredients_note")
    health_food_permit_number = report.get("health_food_permit_number")

    body_contents = _build_summary_intro(report, "#188038", "#E6F4EA")
    if database_incomplete_note:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#FFF4E5",
                "contents": [
                    {"type": "text", "text": _limit_text(database_incomplete_note, 100), "wrap": True, "size": "md", "weight": "bold", "color": "#8A5A00"},
                ],
            }
        )
    product_box_contents = [
        {"type": "text", "text": product_label, "size": "xs", "color": "#5F6368"},
        {"type": "text", "text": _limit_text(product_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
    ]
    # 規則一：brand_name 有可信值才顯示「品牌」；applicant_name 有值才顯示
    # 「申請商」；若只有申請商，僅顯示申請商，不得因為公司名稱存在就推論
    # 品牌，也不得同一個值同時冒充品牌又冒充申請商。
    if brand_name:
        product_box_contents.append(
            {"type": "text", "text": f"品牌：{_limit_text(brand_name, 60)}", "size": "sm", "color": "#5F6368", "wrap": True}
        )
    if applicant_name:
        product_box_contents.append(
            {"type": "text", "text": f"申請商：{_limit_text(applicant_name, 60)}", "size": "sm", "color": "#5F6368", "wrap": True}
        )
    if is_verified_match:
        # 健康食品許可證字號：只有精確查到的產品才顯示，且只接受
        # 「衛部健食字……號」／「衛署健食字……號」格式，避免把一般登錄號、
        # 資料表流水號冒充成健康食品許可證。
        permit_text = f"健康食品許可證：{health_food_permit_number}" if health_food_permit_number else "健康食品許可證：未查到"
        product_box_contents.append({"type": "text", "text": permit_text, "size": "sm", "color": "#5F6368", "wrap": True})
    body_contents.append({"type": "box", "layout": "vertical", "spacing": "xs", "contents": product_box_contents})

    if usage:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#E6F4EA",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": "使用方式", "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": _limit_text(usage, 160), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
                ],
            }
        )

    if has_any_ingredient_item:
        # 依受控對照表的角色分類分區顯示，中文名稱在前、英文原文在後；
        # 不得把賦形劑／膠囊外殼成分（other）與尚未分類成分（unknown）當成
        # 主要營養／機能成分。
        if primary_nutrient_items:
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
            body_contents.append(
                _section("主要營養／機能成分", _ingredient_item_lines(primary_nutrient_items), "#188038")
            )
        if other_formulation_items:
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
            body_contents.append(
                _section("其他配方成分", _ingredient_item_lines(other_formulation_items), "#5F6368")
            )
        if unclassified_ingredient_items:
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
            body_contents.append(
                _section("尚未分類成分", _ingredient_item_lines(unclassified_ingredient_items), "#5F6368")
            )
    # 狀態 C（exact_found_without_ingredients）：已在 report_agent.py 用
    # conclusion_text／ai_summary／key_points 明確表達「產品身分已確認，但
    # 這筆紀錄沒有完整成分表」，不再另外顯示「成分列表」區塊重複同一件事
    # （這個 has_any_ingredient_item 為空的分支，在狀態 D 已被提早導向專屬
    # 精簡版面之後，只會在狀態 C／F 出現）。
    if official_component_items:
        # 狀態 F：官方可確認的保健功效相關成分（規則十四）。每個成分固定
        # 顯示「顯示名稱」「含量」「簡單說明」，說明文字一律來自受控字典
        # （elder_friendly_description），不得由 LLM 即時產生或擴寫。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        component_section_contents = [
            {"type": "text", "text": "官方可確認的保健功效相關成分", "weight": "bold", "size": "md", "color": "#202124"}
        ]
        for item in official_component_items:
            component_section_contents.append(
                {
                    "type": "text",
                    "text": item.get("display_name") or item.get("code") or "",
                    "wrap": True,
                    "size": "lg",
                    "weight": "bold",
                    "color": "#188038",
                }
            )
            display_amount = item.get("display_amount")
            if display_amount:
                component_section_contents.append(
                    {"type": "text", "text": f"含量：{display_amount}", "wrap": True, "size": "sm", "color": "#3C4043"}
                )
            elder_friendly_description = item.get("elder_friendly_description")
            if elder_friendly_description:
                component_section_contents.append(
                    {
                        "type": "text",
                        "text": f"簡單說明：{elder_friendly_description}",
                        "wrap": True,
                        "size": "sm",
                        "color": "#5F6368",
                    }
                )
        body_contents.append({"type": "box", "layout": "vertical", "spacing": "sm", "contents": component_section_contents})

    if user_mentioned_ingredients_note:
        # 使用者提及的成分只是從輸入內容萃取，尚未經 Supabase／Neo4j／TFDA
        # 驗證，不可以混進成分區塊裡，改用獨立、明確標示未經確認的提示。
        body_contents.append(
            {
                "type": "text",
                "text": _limit_text(user_mentioned_ingredients_note, 200),
                "wrap": True,
                "size": "xs",
                "color": "#8A5A00",
            }
        )

    if approved_health_claim_categories:
        # 官方核准保健功效類別：只能來自精確產品紀錄本身的健康食品許可資料
        # （approved_health_claim_categories），沒有資料時整個區塊隱藏，
        # 不得由成分推測，也不得自行擴寫成完整功效描述。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section("官方核准保健功效類別", _limited_items(approved_health_claim_categories, 5, ""), "#188038")
        )

    if approved_health_claim_text:
        # 官方核准宣稱：顯示官方原文（或合理長度節錄），不得由 AI 重寫成
        # 治療效果；approved_health_claim_categories 與這裡完全分開呈現。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section("官方核准宣稱", [_limit_text(approved_health_claim_text, 300)], "#188038")
        )

    if official_component_items:
        # 規則十四：固定的三則重要提醒，不得省略，也不得由 LLM 改寫。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section(
                "重要提醒",
                [
                    "以上為 TFDA 許可資料中的保健功效相關成分，不等於產品的完整原料或完整配方。",
                    "上述數值是每公克中的含量，不代表每顆膠囊的含量。",
                    "成分的一般說明不代表單一成分可以治療疾病。",
                ],
                "#D93025",
            )
        )

    if ingredient_general_descriptions:
        # 成分的一般作用：來自受控成分知識對照，必須加註不代表官方核准功效。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section("成分的一般作用", _limited_items(ingredient_general_descriptions, 5, ""), "#5F6368")
        )
        body_contents.append(
            {
                "type": "text",
                "text": "以上為成分一般資訊，不代表本產品已獲官方核准具有該功效。",
                "wrap": True,
                "size": "xs",
                "color": "#8A5A00",
            }
        )

    if raw_claimed_effects:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("宣稱功效", _limited_items(raw_claimed_effects, 5, ""), "#F29900"))

    if raw_warnings:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("警語", _limited_items(raw_warnings, 4, ""), "#D93025"))

    if is_verified_match:
        # 已驗證產品才附上完整的資料來源說明；查無資料時不要放冗長的資料庫
        # 技術說明，優先提示（拍攝包裝背面）已經在「呷安心建議」顯示過。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": _limit_text(report.get("note", ""), 420), "wrap": True, "size": "xs", "color": "#5F6368"}
        )

    # 狀態 D（not_found）用專屬的副標題，不可以沿用「AI 成分與功效摘要」這種
    # 暗示已經整理出資訊的措辭；狀態 A／B／C（is_verified_match 為真）維持
    # 原本的副標題。
    header_subtitle = "AI 成分與功效摘要" if is_verified_match else "目前查不到可驗證的產品資料"

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle=header_subtitle,
        header_color="#188038",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# D. 交互作用查詢卡
# ---------------------------------------------------------------------------

def build_interaction_flex(report: dict) -> dict:
    """A2 Task 3：True Compact 交互作用查詢主卡。

    真實 LINE E2E 測試發現：舊版一律呼叫 _build_summary_intro()（AI 分析
    摘要／本次重點／呷安心建議）再疊加一個「交互作用警示」區塊，兩段內容
    重複描述同一件事，而且 generate_interaction_report() 從未填入
    interaction_section 欄位，導致一定會 fallback 到 templates.py 本地版
    _build_interaction_section()（用的是舊的 SEVERITY_LABELS，見上方 Task 4
    修正），這是「嚴重程度：高」外露與內容重複兩個問題共同的根因。這裡改成
    只保留「一句話結論」「配對」「一句原因」「一句建議」＋按鈕，不呼叫
    _build_summary_intro()，也不再輸出「AI 分析摘要」「本次重點」「呷安心
    建議」「交互作用警示」這些重複區塊。
    """
    interaction_warnings = report.get("interaction_warnings", []) or []
    knowledge_status = report.get("knowledge_status", "disabled")
    conclusion_emoji = report.get("conclusion_emoji") or ("🔴" if interaction_warnings else "⚪")
    conclusion_text = report.get("conclusion_text") or "本次分析未能得出明確結論。"
    accent_color = "#D93025" if interaction_warnings else "#5F6368"
    background_color = "#FCE8E6" if interaction_warnings else "#F1F3F4"

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text",
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": accent_color,
                },
            ],
        },
    ]

    if interaction_warnings:
        top = interaction_warnings[0]
        subject = _limit_text(top.get("subject", ""), 40)
        object_ = _limit_text(top.get("object", ""), 40)
        description = _limit_text(str(top.get("symptoms") or top.get("description") or "").strip(), 80)
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": f"{subject} × {object_}", "wrap": True, "size": "lg", "weight": "bold", "color": accent_color}
        )
        if description:
            body_contents.append(
                {"type": "text", "text": f"需要留意：{description}", "wrap": True, "size": "md", "color": "#3C4043"}
            )
    else:
        message = _build_knowledge_message(knowledge_status) or {
            "type": "text",
            "text": "目前沒有找到已知的交互作用資料。這不代表絕對安全，如有疑慮請諮詢藥師。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
        }
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(message)

    recommendation = (report.get("recommendations") or ["如有疑慮，請問過醫師或藥師，不要僅依本結果自行判斷。"])[0]
    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "建議", "weight": "bold", "size": "sm", "color": "#188038"},
                {"type": "text", "text": _limit_text(recommendation, 150), "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    header_color = "#D93025" if interaction_warnings else "#5F6368"

    return _build_bubble(
        header_title="交互作用查詢",
        header_subtitle="AI 交互作用篩檢摘要",
        header_color=header_color,
        body_contents=body_contents,
        footer_buttons=_interaction_extension_buttons(report.get("analysis_id")) if interaction_warnings else None,
    )


def _interaction_extension_buttons(analysis_id: str | None) -> list[dict] | None:
    """Task 3：交互作用查詢主卡專用的延伸查詢按鈕「查看詳細原因」／「查看
    資料來源」，沿用同一套 analysis_id／owner／TTL 驗證機制（見 main.py
    _create_interaction_analysis_context()），不建立新的暫存資料結構。
    """
    if not analysis_id:
        return None
    return [
        _postback_button(
            "查看詳細原因",
            f"action=view_interaction_detail&analysis_id={analysis_id}",
            style="primary",
        ),
        _postback_button(
            "查看資料來源",
            f"action=view_sources&analysis_id={analysis_id}",
            style="secondary",
        ),
    ]


def build_interaction_detail_flex(view: dict) -> dict:
    """Task 3／12：「查看詳細原因」postback 顯示的完整交互作用原因列表，
    使用者明確點擊才會看到，不受主卡字數預算限制。
    """
    reasons = view.get("reasons") or ["目前沒有更詳細的交互作用原因說明。"]
    overflow_count = view.get("overflow_count") or 0
    disclaimer = view.get("disclaimer") or ""
    sources = _limited_items(view.get("sources") or [], 4, "系統交互作用知識庫")

    body_contents: list[dict] = [
        _section("詳細原因", reasons, "#D93025", item_size="md"),
    ]
    if overflow_count:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "text": f"另有 {overflow_count} 項內容已分析，此處僅列出較重要項目。", "wrap": True, "size": "xs", "color": "#5F6368"}
        )
    if disclaimer:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append({"type": "text", "text": _limit_text(disclaimer, 220), "wrap": True, "size": "xs", "color": "#5F6368"})
    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "資料來源", "size": "xs", "color": "#5F6368"},
                {"type": "text", "text": "、".join(sources), "wrap": True, "size": "xs", "color": "#5F6368"},
            ],
        }
    )

    return _build_bubble(
        header_title="交互作用詳細原因",
        header_subtitle="完整分析內容",
        header_color="#D93025",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# E. 一般保健需求／類別推薦卡
#
# 服務 category_recommendation_query：使用者只描述健康需求或身體部位
# （例如「保養眼睛」），沒有指定品牌或產品名稱，這張卡只呈現相關保健成分類別，
# 不需要品牌／品名欄位，也不會出現「資訊不足，請補充品牌與產品名稱」。
# ---------------------------------------------------------------------------

def build_category_recommendation_flex(report: dict) -> dict:
    ingredient_categories = _limited_items(
        report.get("ingredient_categories", []), 6, "本次未能歸納出明確的保健成分類別。"
    )
    professional_reminder = report.get("professional_reminder") or (
        "本建議僅供參考，購買或食用前請詢問醫師、藥師或藥局專業人員。"
    )

    body_contents = _build_summary_intro(report, "#188038", "#E6F4EA")
    body_contents += [
        {"type": "separator", "color": "#E0E0E0"},
        _section("相關保健成分類別", ingredient_categories, "#188038"),
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "12px",
            "cornerRadius": "8px",
            "backgroundColor": "#FFF4E5",
            "contents": [
                {
                    "type": "text",
                    "text": _limit_text(professional_reminder, 260),
                    "wrap": True,
                    "size": "md",
                    "weight": "bold",
                    "color": "#8A5A00",
                },
            ],
        },
    ]

    return _build_bubble(
        header_title="一般保健建議",
        header_subtitle="保健成分類別參考（非特定品牌推薦）",
        header_color="#188038",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# 共用 bubble 組裝（把原本 build_risk_report_flex 裡重複的 header/footer 邏輯抽出來）
# 如果你的 templates.py 想保留 build_risk_report_flex 原本的寫法不變，
# 這個 helper 只給新的四張卡片共用即可，不用去改動 build_risk_report_flex。
# ---------------------------------------------------------------------------

def _postback_button(label: str, data: str, style: str = "secondary", display_text: str | None = None) -> dict:
    """一般延伸查詢用的 postback 按鈕（"key=value&..." 格式，與既有
    action=confirm_ingredient_product&stable_id=... 的格式一致），
    與個人化設定專用的 _profile_postback_button()（"profile:{action}" 格式）
    分開，避免混淆兩種不同的 postback data 格式。
    """
    return {
        "type": "button",
        "style": style,
        "height": "sm",
        "action": {
            "type": "postback",
            "label": label,
            "data": data,
            "displayText": display_text or label,
        },
    }


def _extension_query_buttons(analysis_id: str | None) -> list[dict] | None:
    """Product Verification 卡的延伸查詢按鈕：「查看成分風險」「查看資料來源」。

    只有呼叫端（main.py）真的成功建立 analysis_context 並回傳 analysis_id
    時才會顯示這兩顆按鈕；analysis_id 只是不透光的 opaque token（見
    analysis_context.py），不包含產品名稱、品牌、成分、LINE user id 或任何
    健康資訊本身。
    """
    if not analysis_id:
        return None
    return [
        _postback_button(
            "查看成分風險",
            f"action=analyze_ingredient_risk&analysis_id={analysis_id}",
            style="primary",
        ),
        _postback_button(
            "查看資料來源",
            f"action=view_sources&analysis_id={analysis_id}",
            style="secondary",
        ),
    ]


def _product_verification_buttons(analysis_id: str | None) -> list[dict] | None:
    """Task 7／8：產品辨識主卡專用的三顆延伸查詢按鈕，比
    _extension_query_buttons() 多一顆「查看完整標示」（action=view_full_label，
    見 main.py _handle_analysis_extension_postback()），沿用同一套
    analysis_id／owner／TTL 驗證機制，不建立新的暫存資料結構。
    """
    if not analysis_id:
        return None
    return [
        _postback_button(
            "查看成分風險",
            f"action=analyze_ingredient_risk&analysis_id={analysis_id}",
            style="primary",
        ),
        _postback_button(
            "查看完整標示",
            f"action=view_full_label&analysis_id={analysis_id}",
            style="secondary",
        ),
        _postback_button(
            "查看資料來源",
            f"action=view_sources&analysis_id={analysis_id}",
            style="secondary",
        ),
    ]


# ---------------------------------------------------------------------------
# Answer-First, Compact UX Patch Task L：語音 registration_query STT 誤聽
# 候選建議卡。使用者必須明確點擊「是，查這個」才會套用候選，在那之前只是
# 建議，不自動 correction。
# ---------------------------------------------------------------------------


def build_speech_candidate_confirmation_flex(heard_name: str, candidate_name: str, token: str) -> dict:
    body_contents = [
        {"type": "text", "text": "語音辨識可能有誤", "weight": "bold", "size": "lg", "color": "#202124", "wrap": True},
        {
            "type": "text",
            "text": f"我聽到的產品名稱可能有誤，您是想查「{candidate_name}」嗎？",
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
            "margin": "md",
        },
        {
            "type": "text",
            "text": f"（本次語音辨識結果：「{heard_name}」）",
            "wrap": True,
            "size": "xs",
            "color": "#5F6368",
            "margin": "sm",
        },
    ]
    footer_buttons = [
        _postback_button(
            "是，查這個",
            f"action=confirm_speech_candidate&token={token}",
            style="primary",
            display_text=f"是，查「{candidate_name}」",
        ),
        _postback_button(
            "重新說一次",
            f"action=decline_speech_candidate&token={token}",
            style="secondary",
            display_text="重新說一次",
        ),
    ]
    return _build_bubble(
        header_title="產品名稱確認",
        header_subtitle="語音查詢輔助",
        header_color="#7189A6",
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


def _build_bubble(
    header_title: str,
    header_subtitle: str,
    header_color: str,
    body_contents: list[dict],
    footer_buttons: list[dict] | None = None,
) -> dict:
    footer_contents: list[dict] = list(footer_buttons or [])
    footer_contents.append(
        {
            "type": "text",
            "text": "僅供參考，非醫療建議，重要決策請諮詢專業人士。",
            "wrap": True,
            "size": "xs",
            "color": "#5F6368",
            "margin": "md" if footer_buttons else "none",
        }
    )
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "spacing": "sm",
            "backgroundColor": header_color,
            "contents": [
                {"type": "text", "text": header_title, "weight": "bold", "size": "lg", "color": "#FFFFFF"},
                {"type": "text", "text": header_subtitle, "size": "xs", "color": "#FFFFFF"},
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
            "spacing": "sm",
            "backgroundColor": "#F8F9FA",
            "contents": footer_contents,
        },
    }


# ---------------------------------------------------------------------------
# F. LINE 個人化安全設定檔 MVP
#
# 使用者可自願填寫過敏成分、慢性病、目前使用的保健品等，之後查詢產品或成分
# 時，系統會優先顯示與使用者設定較相關的提醒。本輪只做比賽版 MVP，不建立
# 複雜的醫療檔案系統，也不會自動診斷或推測疾病。
#
# postback data 一律使用 "profile:{action}" 格式（與其餘卡片既有的
# "key=value&..." 格式不同，這是本功能專用的固定格式），由
# main.py::_handle_postback_event() 依 "profile:" 前綴優先分派。
# ---------------------------------------------------------------------------


def _profile_postback_button(label: str, action: str, style: str = "primary", display_text: str | None = None) -> dict:
    return {
        "type": "button",
        "style": style,
        "height": "sm",
        "action": {
            "type": "postback",
            "label": label,
            "data": f"profile:{action}",
            "displayText": display_text or label,
        },
    }


def build_onboarding_intro_flex() -> dict:
    """加好友後顯示的個人化設定邀請卡：「開始設定」／「先略過」二選一，
    在使用者尚未同意前，不建立任何完整健康設定內容。
    """
    body_contents = [
        {
            "type": "text",
            "text": (
                "您可以自願填寫目前使用的保健品、過敏成分與健康注意事項。\n"
                "之後查詢產品時，系統會優先顯示與您較相關的提醒。\n"
                "此設定為選填，之後可以修改或刪除。"
            ),
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
        },
        _profile_postback_button("開始設定", "start", style="primary"),
        _profile_postback_button("先略過", "skip", style="secondary"),
    ]
    return _build_bubble(
        header_title="建立個人化安全設定",
        header_subtitle="選填，可隨時修改或刪除",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


_ONBOARDING_STEP_LABELS = {
    "current_supplements": "目前固定使用的保健品",
    "chronic_conditions": "健康狀況",
    "allergies": "過敏或不適合成分",
    "special_conditions": "特殊生理狀況",
    "medication_or_diet_notes": "用藥或飲食注意事項",
}


def build_onboarding_confirmation_flex(draft_profile: dict) -> dict:
    """五步驟填寫完成後的確認畫面：逐項列出剛剛填寫的內容，供使用者確認。"""
    body_contents = [
        {"type": "text", "text": "【個人化安全設定確認】", "weight": "bold", "size": "md", "color": "#202124"},
    ]
    for step, label in _ONBOARDING_STEP_LABELS.items():
        values = draft_profile.get(step) or []
        display_value = "、".join(values) if values else "未填寫"
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": label, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": _limit_text(display_value, 120), "size": "md", "color": "#202124", "wrap": True},
                ],
            }
        )
    body_contents.append(
        {
            "type": "text",
            "text": "以上資料皆為您自願提供，之後可隨時修改或刪除。\n請確認是否儲存個人化安全設定。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
        }
    )
    body_contents.extend(
        [
            _profile_postback_button("確認儲存", "confirm", style="primary"),
            _profile_postback_button("重新填寫", "restart", style="secondary"),
            _profile_postback_button("取消設定", "cancel", style="secondary"),
        ]
    )
    return _build_bubble(
        header_title="確認個人化設定",
        header_subtitle="確認後才會正式儲存",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_profile_menu_flex() -> dict:
    """使用者輸入「個人化設定」或觸發 profile:menu 時顯示的選單。"""
    body_contents = [
        {"type": "text", "text": "請選擇要進行的操作：", "wrap": True, "size": "md", "color": "#3C4043"},
        _profile_postback_button("查看目前設定", "view", style="primary"),
        _profile_postback_button("修改設定", "edit", style="secondary"),
        _profile_postback_button("刪除個人化設定", "delete_request", style="secondary"),
        _profile_postback_button("關閉", "close", style="secondary"),
    ]
    return _build_bubble(
        header_title="個人化設定",
        header_subtitle="查看／修改／刪除",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_profile_view_flex(profile: dict | None) -> dict:
    """「查看目前設定」：只顯示已完成、已同意套用的正式欄位內容。"""
    if not profile or profile.get("onboarding_status") != "completed" or not profile.get("consent_personalization"):
        body_contents = [
            {
                "type": "text",
                "text": "您目前尚未建立個人化設定，輸入「個人化設定」即可開始填寫。",
                "wrap": True,
                "size": "md",
                "color": "#3C4043",
            }
        ]
        return _build_bubble(
            header_title="目前的個人化設定",
            header_subtitle="尚未建立",
            header_color="#5F6368",
            body_contents=body_contents,
        )

    body_contents = []
    for step, label in _ONBOARDING_STEP_LABELS.items():
        values = profile.get(step) or []
        display_value = "、".join(values) if values else "（未填寫）"
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "text": label, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "text": _limit_text(display_value, 120), "size": "md", "color": "#202124", "wrap": True},
                ],
            }
        )
    last_reviewed = profile.get("last_reviewed_at")
    source_note = f"個人設定資料：由您自行提供（最後更新：{last_reviewed}）" if last_reviewed else "個人設定資料：由您自行提供"
    body_contents.append({"type": "text", "text": source_note, "wrap": True, "size": "xs", "color": "#5F6368"})
    return _build_bubble(
        header_title="目前的個人化設定",
        header_subtitle="由您自行提供",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_profile_delete_confirm_flex() -> dict:
    """刪除個人化設定的二次確認畫面。"""
    body_contents = [
        {
            "type": "text",
            "text": "確定要刪除您的個人化設定嗎？刪除後將不再套用先前的個人化提醒，此動作無法復原。",
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
        },
        _profile_postback_button("確定刪除", "delete_confirm", style="primary"),
        _profile_postback_button("取消", "menu", style="secondary"),
    ]
    return _build_bubble(
        header_title="確認刪除個人化設定",
        header_subtitle="此動作無法復原",
        header_color="#D93025",
        body_contents=body_contents,
    )
