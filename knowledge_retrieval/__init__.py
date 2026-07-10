from pathlib import Path
import os
import sys

MODULE_ROOT = Path(__file__).resolve().parent
module_root_path = str(MODULE_ROOT)
sys.path = [path for path in sys.path if path != module_root_path]
sys.path.insert(0, module_root_path)

module_root_text = os.path.normcase(module_root_path)
for module_name in list(sys.modules):
    if module_name == "config" or module_name.startswith("config."):
        module = sys.modules.get(module_name)
        module_file = getattr(module, "__file__", "")
        module_file_text = os.path.normcase(str(Path(module_file).resolve())) if module_file else ""
        if not module_file_text or not module_file_text.startswith(module_root_text):
            sys.modules.pop(module_name, None)


from .src.knowledge_retrieval_service import retrieve_health_interactions
