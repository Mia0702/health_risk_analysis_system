"""迴歸測試：LINE channel access token／channel secret 不得被印出明碼到主控台。

失敗案例：line_demo_app/app_config.py 模組層級曾經直接
`print("ACCESS =", LINE_CHANNEL_ACCESS_TOKEN)` 與
`print("SECRET =", LINE_CHANNEL_SECRET)`，只要任何程式（包含這次驗收用的
唯讀腳本）import 到 app_config／line_utils／researcher_agent，就會把
LINE 憑證明碼印到 stdout，可能外洩到主控台或任何收集 log 的系統。

規則：
- 只能顯示「已設定／未設定」狀態，不可以顯示金鑰／權杖本身的內容。
- 需要用全新的子行程驗證（同一個 pytest 行程內模組只會被 import 一次，
  用 monkeypatch 或 reload 都無法真實重現「模組層級 print 在 import 當下
  執行」這件事，必須真的另開一個 python 行程）。
"""
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LINE_DEMO_APP_DIR = REPO_ROOT / "line_demo_app"

FAKE_ACCESS_TOKEN = "TEST-SENTINEL-ACCESS-TOKEN-8f3d9c2a1b"
FAKE_CHANNEL_SECRET = "TEST-SENTINEL-CHANNEL-SECRET-6e7b4a09"


def _run_import_in_subprocess(import_code: str, access_token, channel_secret) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    # Windows 主控台預設用 cp950/ANSI codepage，子行程印出「已設定／未設定」這種
    # 中文字會變成無法解碼的亂碼，與本次要驗證的憑證外洩問題無關，
    # 強制子行程用 UTF-8 輸出，才能穩定比對中文字樣。
    env["PYTHONIOENCODING"] = "utf-8"
    if access_token is not None:
        env["LINE_CHANNEL_ACCESS_TOKEN"] = access_token
    if channel_secret is not None:
        env["LINE_CHANNEL_SECRET"] = channel_secret

    code = (
        "import sys\n"
        "from pathlib import Path\n"
        f"BASE_DIR = Path(r{str(LINE_DEMO_APP_DIR)!r})\n"
        "sys.path.insert(0, str(BASE_DIR))\n"
        "sys.path.insert(0, str(BASE_DIR.parent))\n"
        f"{import_code}\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        timeout=60,
    )


def test_importing_app_config_does_not_print_real_credential_values():
    result = _run_import_in_subprocess(
        "import app_config", FAKE_ACCESS_TOKEN, FAKE_CHANNEL_SECRET
    )
    combined_output = (result.stdout + result.stderr).decode("utf-8", errors="replace")

    assert FAKE_ACCESS_TOKEN not in combined_output
    assert FAKE_CHANNEL_SECRET not in combined_output
    assert "已設定" in combined_output


def test_importing_app_config_shows_not_set_when_credentials_missing():
    result = _run_import_in_subprocess("import app_config", "", "")
    combined_output = (result.stdout + result.stderr).decode("utf-8", errors="replace")

    assert "未設定" in combined_output


def test_importing_line_utils_does_not_leak_credentials():
    result = _run_import_in_subprocess(
        "from line_demo_app import line_utils", FAKE_ACCESS_TOKEN, FAKE_CHANNEL_SECRET
    )
    combined_output = (result.stdout + result.stderr).decode("utf-8", errors="replace")

    assert FAKE_ACCESS_TOKEN not in combined_output
    assert FAKE_CHANNEL_SECRET not in combined_output


def test_importing_researcher_agent_does_not_leak_credentials():
    result = _run_import_in_subprocess(
        "from line_demo_app import researcher_agent", FAKE_ACCESS_TOKEN, FAKE_CHANNEL_SECRET
    )
    combined_output = (result.stdout + result.stderr).decode("utf-8", errors="replace")

    assert FAKE_ACCESS_TOKEN not in combined_output
    assert FAKE_CHANNEL_SECRET not in combined_output
