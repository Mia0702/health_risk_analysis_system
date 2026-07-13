from official_web_retrieval.src import link_tool_bridge


OFFICIAL_URL = "https://www.fda.gov.tw/tc/sitecontent.aspx?sid=1776"


def page(url=OFFICIAL_URL, text="魚油健康食品規格與成分說明", title="魚油健康食品規格標準"):
    return {
        "status": "success",
        "source": {"tool": "link_tool", "type": "webpage"},
        "input": {"original_url": url, "normalized_url": url},
        "content": {
            "final_url": url,
            "title": title,
            "text": text,
            "extraction_method": "test",
        },
        "embedded_images": [],
    }


def test_rejected_domain_never_calls_link_tool(monkeypatch):
    monkeypatch.setattr(link_tool_bridge, "load_tool_function", lambda name: (_ for _ in ()).throw(AssertionError("must not load")))
    result = link_tool_bridge.extract_official_candidate_page("https://shop.example.com/fish-oil", "魚油規格")
    assert result["status"] == "rejected"
    assert result["link_tool_result"] is None


def test_bridge_reuses_link_tool_with_outputs_disabled(monkeypatch):
    captured = {}
    def fake_analyze_link(**kwargs):
        captured.update(kwargs)
        return page()
    monkeypatch.setattr(link_tool_bridge, "load_tool_function", lambda name: fake_analyze_link)
    result = link_tool_bridge.extract_official_candidate_page(OFFICIAL_URL, "魚油規格")
    assert captured == {"url": OFFICIAL_URL, "save_outputs": False}
    assert result["status"] == "success"
    assert result["verified_evidence"]["extracted_by"] == "link_tool_bridge"


def test_successful_extraction_is_not_automatically_verified(monkeypatch):
    monkeypatch.setattr(link_tool_bridge, "load_tool_function", lambda name: lambda **kwargs: page(text="完全不相關的頁面內容", title="其他公告"))
    result = link_tool_bridge.extract_official_candidate_page(OFFICIAL_URL, "魚油規格")
    assert result["status"] == "not_relevant"
    assert result["verification_status"] == "unverified"
    assert result["verified_evidence"] is None


def test_redirect_to_nonofficial_domain_is_rejected_after_extraction(monkeypatch):
    monkeypatch.setattr(link_tool_bridge, "load_tool_function", lambda name: lambda **kwargs: page(url="https://example.com/article"))
    result = link_tool_bridge.extract_official_candidate_page(OFFICIAL_URL, "魚油規格")
    assert result["status"] == "rejected"
    assert result["page_validation"]["is_valid"] is False


def test_homepage_and_search_page_are_rejected_without_network(monkeypatch):
    monkeypatch.setattr(link_tool_bridge, "load_tool_function", lambda name: (_ for _ in ()).throw(AssertionError("must not load")))
    for url in ["https://www.fda.gov.tw/", "https://www.fda.gov.tw/search?q=魚油"]:
        assert link_tool_bridge.extract_official_candidate_page(url, "魚油")["status"] == "rejected"
