"""Общая конфигурация тестов tracking.

JWT_SECRET должен быть известен до импорта `app.main`, потому что
зависимость авторизации создаётся на уровне модуля.
"""
import os

os.environ.setdefault("JWT_SECRET", "test-secret-key-for-unit-tests-only")
