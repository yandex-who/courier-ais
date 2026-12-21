"""Регенерация OpenAPI-схемы сервиса core — docs/openapi/core.json.

Запуск (из backend/core, рядом с common/):
    python export_openapi.py

Файл пишется в docs/openapi/core.json В КОРНЕ репозитория (рядом с backend/
и mobile/) — оттуда его читает генератор типов мобильного клиента
(mobile/package.json, `npm run gen:api`). Раньше спецификация
жила в backend/core/core.json, и mobile не находил её (ревью, пункт 6).
Также в корне есть скрипт scripts/export_openapi.py (запуск без cd в core).

Переопределить путь можно переменной окружения CORE_OPENAPI_OUT:
    CORE_OPENAPI_OUT=/tmp/core.json python export_openapi.py
(например, в CI/контейнере, где репозитория целиком нет).

Формат прежний: UTF-8 без BOM, ensure_ascii=False (кириллица как есть),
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


def _out_path() -> str:
    """docs/openapi/core.json в корне репозитория (backend/core/../..).

    env CORE_OPENAPI_OUT позволяет положить файл в другое место (CI,
    контейнер без полного чекаута репозитория).
    """
    env_override = os.environ.get("CORE_OPENAPI_OUT")
    if env_override:
        return env_override
    repo_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    return os.path.join(repo_root, "docs", "openapi", "core.json")


def main() -> None:
    schema = app.openapi()
    out_path = _out_path()
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(schema, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"written: {out_path} ({os.path.getsize(out_path)} bytes)")
    print(f"paths: {len(schema['paths'])}, schemas: {len(schema['components']['schemas'])}")


if __name__ == "__main__":
    main()
