"""Регенерация core.json — OpenAPI-схемы сервиса core.

Запуск (из backend/core, рядом с common/):
    python export_openapi.py

Файл пишется в корень сервиса (core.json), формат соответствует
существующему: UTF-8 без BOM, ensure_ascii=False (кириллица как есть),
indent=2, перевод строки в конце файла.

Почему регенерация, а не правка руками: OpenAPI-схема — производная от
кода (роутеры, pydantic-схемы, responses). Рукописный JSON расходится с
кодом при каждом изменении — как случилось с /v1/auth/logout, который
жил в core.json заглушкой, пока эндпоинта в коде уже не было.
"""
from __future__ import annotations

import json
import os
import sys

# common/ должен быть виден как пакет: запускаем из backend/core.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app  # noqa: E402


def main() -> None:
    schema = app.openapi()
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "core.json")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(schema, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"written: {out_path} ({os.path.getsize(out_path)} bytes)")
    print(f"paths: {len(schema['paths'])}, schemas: {len(schema['components']['schemas'])}")


if __name__ == "__main__":
    main()
