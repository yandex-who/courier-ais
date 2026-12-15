"""Юнит-тест app.config: fail-fast на JWT_SECRET (ревью: небезопасный дефолт).

Отдельный subprocess: config проверяет переменные при импорте, а в процессе
тестов JWT_SECRET уже задан conftest-ом. Запускаем свежий python без
переменной и смотрим на падение.
"""
import os
import subprocess
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
PY = sys.executable


def _run(code: str, env: dict) -> subprocess.CompletedProcess:
    """Свежий python с заданным env (PYTHONPATH — корень сервиса core)."""
    return subprocess.run(
        [PY, "-c", code],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _env(**overrides) -> dict:
    e = os.environ.copy()
    e.pop("JWT_SECRET", None)
    # Наследуем PYTHONPATH pytest-процесса (core + common уже там).
    e.setdefault("PYTHONPATH", os.environ.get("PYTHONPATH", REPO_ROOT))
    if not e.get("PYTHONPATH"):
        e["PYTHONPATH"] = REPO_ROOT
    # venv-пакеты должны быть доступны child-процессу.
    e.setdefault("PATH", os.environ.get("PATH", ""))
    e.update(overrides)
    return e


class TestJwtSecretFailFast:
    def test_no_jwt_secret_crashes_on_import(self):
        r = _run("import app.config", _env())
        assert r.returncode != 0
        assert "JWT_SECRET" in r.stderr

    def test_short_jwt_secret_crashes(self):
        r = _run("import app.config", _env(JWT_SECRET="short"))
        assert r.returncode != 0
        assert "too short" in r.stderr

    def test_valid_jwt_secret_imports(self):
        r = _run("import app.config", _env(JWT_SECRET="x" * 32))
        assert r.returncode == 0, r.stderr


class TestValidateConfig:
    def _check(self, code: str, **overrides) -> subprocess.CompletedProcess:
        """validate_config в свежем процессе с заданными TTL."""
        full_code = (
            "from app.config import validate_config, ConfigError\n"
            "try:\n"
            "    validate_config()\n"
            "    raise SystemExit(0)\n"
            "except ConfigError:\n"
            "    raise SystemExit(1)\n"
        )
        return _run(full_code, _env(JWT_SECRET="x" * 32, **overrides))

    def test_zero_access_ttl_rejected(self):
        r = self._check("", ACCESS_TTL_MINUTES="0")
        assert r.returncode == 1

    def test_refresh_shorter_than_access_rejected(self):
        r = self._check("", ACCESS_TTL_MINUTES="60", REFRESH_TTL_MINUTES="30")
        assert r.returncode == 1

    def test_weak_password_policy_rejected(self):
        r = self._check("", PASSWORD_MIN_LENGTH="4")
        assert r.returncode == 1

    def test_sane_config_passes(self):
        r = self._check("")
        assert r.returncode == 0
