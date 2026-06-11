from line_demo_app.input_router import is_url, detect_text_input_type


def test_is_url_with_http():
    assert is_url("http://example.com")


def test_is_url_with_https():
    assert is_url("https://www.example.com/path?query=1")


def test_is_url_with_plain_text():
    assert not is_url("這不是網址")


def test_detect_text_input_type():
    assert detect_text_input_type("https://example.com") == "link"
    assert detect_text_input_type("請問這個產品安全嗎") == "text"
