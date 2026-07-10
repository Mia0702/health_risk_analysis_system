from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]

if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

for module_name in list(sys.modules):
    if (
        module_name == "src"
        or module_name.startswith("src.")
        or module_name == "config"
        or module_name.startswith("config.")
    ):
        sys.modules.pop(module_name, None)
