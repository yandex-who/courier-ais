"""conftest.py в корне core: чтобы `pytest tests/` работал локально без
PYTHONPATH. CI уже кладёт backend/ в sys.path — этот файл ничего не меняет,
только страхует локальные запуски."""
import os
import sys

_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)
