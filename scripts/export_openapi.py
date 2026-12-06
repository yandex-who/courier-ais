"""
Выгрузка OpenAPI-спецификации сервиса core в docs/openapi/core.json.

Запуск (из корня репозитория):

    cd backend/core
    PYTHONPATH=.. uv run python ../../scripts/export_openapi.py

Или, если запускаете из корня:

    PYTHONPATH=backend uv run python scripts/export_openapi.py

Файл docs/openapi/core.json (v0) используется Пашей для генерации
TypeScript-типов и мок-сервера мобильного приложения.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    # Добавить backend/ и backend/core/ в sys.path, чтобы видеть common и app.
    here = Path(__file__).resolve().parent
    repo_root = here.parent
    backend_dir = repo_root / "backend"
    core_dir = backend_dir / "core"
    sys.path.insert(0, str(backend_dir))
    sys.path.insert(0, str(core_dir))

    # Импорт после настройки sys.path.
    from app.main import app  # type: ignore

    openapi = app.openapi()

    out_dir = repo_root / "docs" / "openapi"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "core.json"

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(openapi, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"OpenAPI v0 выгружен: {out_path}")
    print(f"Размер: {out_path.stat().st_size} байт")
    print(f"Путей: {len(openapi.get('paths', {}))}")
    print(f"Схем: {len(openapi.get('components', {}).get('schemas', {}))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
