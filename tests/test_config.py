"""Tests for the application configuration layer (ticket S2-INFRA-017).

Acceptance criteria covered:
  AC1 - three prod startup failure cases (APP_DEBUG=true, CORS containing *,
        APP_DATABASE_URL missing sslmode=require) all raise ConfigError
  AC2 - startup failure logs contain only field names, never field values
  AC3 - sensitive fields render as ********** in print(settings) / repr / logs
  AC4 - scripts/check_env_docs.py verifies docs/env-vars.md <-> Settings 1:1
"""
from __future__ import annotations

import importlib.util
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import (  # noqa: E402
    AppEnv,
    ConfigError,
    LogLevel,
    check_lines,
    env_var_names,
    get_settings,
    load_settings,
    main,
    sensitive_env_var_names,
)

SECRET_DB_PROD = "PROD-DB-SECRET-7c1e"
SECRET_REDIS_PROD = "PROD-REDIS-SECRET-4b9d"

PROD_ENV = {
    "APP_ENV": "prod",
    "APP_DEBUG": "false",
    "APP_LOG_LEVEL": "INFO",
    "APP_DATABASE_URL": (
        f"postgresql+psycopg://app_user:{SECRET_DB_PROD}"
        "@db.internal:5432/member_space?sslmode=require"
    ),
    "APP_REDIS_URL": f"redis://:{SECRET_REDIS_PROD}@redis.internal:6379/0",
    "APP_OSS_ENDPOINT": "https://oss-cn-hangzhou.example.invalid",
    "APP_OSS_BUCKET_MEDIA": "member-space-media-prod",
    "APP_OSS_BUCKET_EXPORTS": "member-space-exports-prod",
    "APP_KMS_REGION": "cn-hangzhou",
    "APP_JWT_ISSUER": "https://auth.member-space.example.invalid",
    "APP_JWT_ACCESS_TTL_SECONDS": "900",
    "APP_CORS_ORIGINS": "https://app.member-space.example.invalid",
}

CHECK_LINE_RE = re.compile(r"APP_[A-Z0-9_]+: (set|unset)")


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Isolated environment: no APP_* variables, cwd is an empty temp dir."""
    for key in list(os.environ):
        if key.upper().startswith("APP_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)

    def apply(values: dict[str, str]) -> None:
        for key, value in values.items():
            monkeypatch.setenv(key, value)

    return apply


def _write_dotenv(path: Path, values: dict[str, str]) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")


def _load_checker_module():
    spec = importlib.util.spec_from_file_location(
        "check_env_docs", ROOT / "scripts" / "check_env_docs.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- basics


def test_valid_prod_settings_load(env):
    env(PROD_ENV)
    settings = load_settings()
    assert settings.env is AppEnv.PROD
    assert settings.debug is False
    assert settings.log_level is LogLevel.INFO
    assert settings.jwt_access_ttl_seconds == 900
    assert settings.cors_origin_list == ["https://app.member-space.example.invalid"]
    assert settings.database_url.get_secret_value().endswith("sslmode=require")
    assert isinstance(settings.database_url, SecretStr)
    assert isinstance(settings.redis_url, SecretStr)


def test_settings_has_all_required_env_variables():
    assert env_var_names() == [
        "APP_ENV",
        "APP_DEBUG",
        "APP_LOG_LEVEL",
        "APP_DATABASE_URL",
        "APP_REDIS_URL",
        "APP_OSS_ENDPOINT",
        "APP_OSS_BUCKET_MEDIA",
        "APP_OSS_BUCKET_EXPORTS",
        "APP_KMS_REGION",
        "APP_JWT_ISSUER",
        "APP_JWT_ACCESS_TTL_SECONDS",
        "APP_CORS_ORIGINS",
    ]
    assert sensitive_env_var_names() == ["APP_DATABASE_URL", "APP_REDIS_URL"]


def test_cors_origins_comma_separated_and_log_level_case_insensitive(env):
    env(
        {
            **PROD_ENV,
            "APP_CORS_ORIGINS": " https://a.example.invalid , https://b.example.invalid ,",
            "APP_LOG_LEVEL": "info",
        }
    )
    settings = load_settings()
    assert settings.cors_origin_list == [
        "https://a.example.invalid",
        "https://b.example.invalid",
    ]
    assert settings.log_level is LogLevel.INFO


def test_non_prod_environments_skip_prod_only_rules(env):
    for name, expected in (("dev", AppEnv.DEV), ("test", AppEnv.TEST)):
        env(
            {
                **PROD_ENV,
                "APP_ENV": name,
                "APP_DEBUG": "true",
                "APP_CORS_ORIGINS": "*",
                "APP_DATABASE_URL": (
                    "postgresql+psycopg://app_user:local-pw@localhost:5432/member_space"
                ),
            }
        )
        settings = load_settings()
        assert settings.env is expected
        assert settings.debug is True


def test_only_app_prefixed_variables_are_read(env):
    # Same names without the APP_ prefix must not satisfy the settings.
    partial = {k: v for k, v in PROD_ENV.items() if k != "APP_DATABASE_URL"}
    partial["DATABASE_URL"] = PROD_ENV["APP_DATABASE_URL"]
    env(partial)
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_DATABASE_URL"]


def test_unknown_app_variables_are_ignored(env):
    env({**PROD_ENV, "APP_UNRELATED_FLAG": "1"})
    settings = load_settings()
    assert settings.env is AppEnv.PROD


# ------------------------------------------- AC1: three prod startup failures


def test_prod_debug_true_fails(env):
    env({**PROD_ENV, "APP_DEBUG": "true"})
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_DEBUG"]


def test_prod_cors_wildcard_fails(env):
    env({**PROD_ENV, "APP_CORS_ORIGINS": "https://app.member-space.example.invalid,*"})
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_CORS_ORIGINS"]


def test_prod_database_without_sslmode_require_fails(env):
    env(
        {
            **PROD_ENV,
            "APP_DATABASE_URL": (
                f"postgresql+psycopg://app_user:{SECRET_DB_PROD}"
                "@db.internal:5432/member_space?sslmode=disable"
            ),
        }
    )
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_DATABASE_URL"]
    assert SECRET_DB_PROD not in str(excinfo.value)


def test_all_three_prod_failures_are_listed_together(env):
    env(
        {
            **PROD_ENV,
            "APP_DEBUG": "true",
            "APP_CORS_ORIGINS": "*",
            "APP_DATABASE_URL": "postgresql+psycopg://app_user:pw@db.internal:5432/member_space",
        }
    )
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == [
        "APP_CORS_ORIGINS",
        "APP_DATABASE_URL",
        "APP_DEBUG",
    ]


def test_missing_fields_are_reported_by_name(env, caplog):
    partial = {
        k: v for k, v in PROD_ENV.items() if k not in ("APP_REDIS_URL", "APP_JWT_ACCESS_TTL_SECONDS")
    }
    env(partial)
    with caplog.at_level(logging.ERROR, logger="app.core.config"):
        with pytest.raises(ConfigError) as excinfo:
            load_settings()
    assert excinfo.value.fields == ["APP_JWT_ACCESS_TTL_SECONDS", "APP_REDIS_URL"]
    log_text = "\n".join(record.getMessage() for record in caplog.records)
    assert log_text.strip() == (
        "Configuration validation failed: APP_JWT_ACCESS_TTL_SECONDS, APP_REDIS_URL"
    )


def test_invalid_enum_and_type_reported_without_values(env):
    env(
        {
            **PROD_ENV,
            "APP_ENV": "staging",
            "APP_JWT_ACCESS_TTL_SECONDS": "not-a-number-xyz",
        }
    )
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_ENV", "APP_JWT_ACCESS_TTL_SECONDS"]
    assert "staging" not in str(excinfo.value)
    assert "not-a-number-xyz" not in str(excinfo.value)


def test_non_positive_ttl_is_rejected(env):
    env({**PROD_ENV, "APP_JWT_ACCESS_TTL_SECONDS": "0"})
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_JWT_ACCESS_TTL_SECONDS"]


# ---------------------------- AC2: failure logs list field names, not values


def test_failure_logs_contain_only_field_names_not_values(env, caplog):
    env(
        {
            **PROD_ENV,
            "APP_DEBUG": "true",
            "APP_CORS_ORIGINS": "https://app.member-space.example.invalid,*",
            "APP_DATABASE_URL": (
                f"postgresql+psycopg://app_user:{SECRET_DB_PROD}"
                "@db.internal:5432/member_space"
            ),
        }
    )
    with caplog.at_level(logging.ERROR, logger="app.core.config"):
        with pytest.raises(ConfigError) as excinfo:
            load_settings()
    log_text = "\n".join(record.getMessage() for record in caplog.records).strip()
    # The logged line is exactly the fixed prefix plus field names.
    assert log_text == (
        "Configuration validation failed: APP_CORS_ORIGINS, APP_DATABASE_URL, APP_DEBUG"
    )
    for name in ("APP_CORS_ORIGINS", "APP_DATABASE_URL", "APP_DEBUG"):
        assert name in log_text
        assert name in str(excinfo.value)
    for value in (SECRET_DB_PROD, SECRET_REDIS_PROD, "postgresql", "db.internal", "sslmode"):
        assert value not in log_text
        assert value not in str(excinfo.value)
    assert "true" not in log_text.lower()


# --------------------------------- AC3: sensitive fields masked in print/repr


def test_sensitive_fields_print_as_masked(env, capsys):
    env(PROD_ENV)
    settings = load_settings()
    print(settings)
    printed = capsys.readouterr().out
    assert printed.count("**********") == 2
    assert "database_url=" in printed
    assert "redis_url=" in printed
    for secret in (SECRET_DB_PROD, SECRET_REDIS_PROD):
        assert secret not in printed
        assert secret not in repr(settings)
        assert secret not in str(settings)


def test_settings_logged_object_masks_secrets(env, caplog):
    env(PROD_ENV)
    settings = load_settings()
    with caplog.at_level(logging.INFO, logger="tests.settings"):
        logging.getLogger("tests.settings").info("settings loaded: %s", settings)
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "**********" in text
    assert SECRET_DB_PROD not in text
    assert SECRET_REDIS_PROD not in text


# --------------------------- AC4: docs/env-vars.md <-> Settings one-to-one


def test_env_docs_match_settings_one_to_one():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_env_docs.py")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "RESULT: PASS" in proc.stdout
    assert "one-to-one correspondence" in proc.stdout


def test_env_docs_checker_detects_missing_and_doc_only_rows(tmp_path):
    checker = _load_checker_module()
    docs = (ROOT / "docs" / "env-vars.md").read_text(encoding="utf-8")
    lines = [
        line
        for line in docs.splitlines()
        if not line.strip().startswith("| `APP_REDIS_URL`")
    ]
    broken = tmp_path / "env-vars.md"
    broken.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, report = checker.check(broken)
    assert ok is False
    assert any("MISSING from docs: APP_REDIS_URL" in line for line in report)

    extra_row = "| `APP_NOT_A_FIELD` | bogus | `x` | x | x | x | No | Environment variable |"
    broken.write_text("\n".join(lines) + "\n" + extra_row + "\n", encoding="utf-8")
    ok, report = checker.check(broken)
    assert ok is False
    assert any("APP_NOT_A_FIELD" in line for line in report)


# ------------------------------------------------------------ .env loading


def test_dev_loads_dotenv_file(env, tmp_path):
    env({"APP_ENV": "dev"})
    dotenv = {k: v for k, v in PROD_ENV.items() if k != "APP_ENV"}
    dotenv["APP_DEBUG"] = "true"
    dotenv["APP_LOG_LEVEL"] = "DEBUG"
    dotenv["APP_CORS_ORIGINS"] = "http://localhost:5173,http://localhost:3000"
    _write_dotenv(tmp_path / ".env", dotenv)
    settings = load_settings()
    assert settings.env is AppEnv.DEV
    assert settings.debug is True
    assert settings.log_level is LogLevel.DEBUG
    assert settings.cors_origin_list == ["http://localhost:5173", "http://localhost:3000"]


def test_dotenv_is_ignored_in_prod_env(env, tmp_path):
    _write_dotenv(tmp_path / ".env", PROD_ENV)
    partial = {k: v for k, v in PROD_ENV.items() if k != "APP_REDIS_URL"}
    env(partial)
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == ["APP_REDIS_URL"]


def test_dotenv_is_ignored_in_test_env(env, tmp_path):
    _write_dotenv(tmp_path / ".env", {**PROD_ENV, "APP_ENV": "test"})
    env({"APP_ENV": "test"})
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    # APP_ENV is set; the other 11 variables exist only in .env and must stay missing.
    assert excinfo.value.fields == sorted(
        name for name in env_var_names() if name != "APP_ENV"
    )


def test_dotenv_not_loaded_when_app_env_is_unset(env, tmp_path):
    _write_dotenv(tmp_path / ".env", {**PROD_ENV, "APP_ENV": "dev"})
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert excinfo.value.fields == sorted(env_var_names())


def test_explicit_env_file_is_ignored_unless_dev(env, tmp_path):
    custom = tmp_path / "custom.env"
    _write_dotenv(custom, PROD_ENV)
    partial = {k: v for k, v in PROD_ENV.items() if k != "APP_DEBUG"}
    env(partial)
    with pytest.raises(ConfigError) as excinfo:
        load_settings(env_file=custom)
    assert excinfo.value.fields == ["APP_DEBUG"]


# ----------------------------------------------------------- check command


def test_check_lines_report_presence_only(env):
    partial = {
        k: v for k, v in PROD_ENV.items() if k not in ("APP_REDIS_URL", "APP_KMS_REGION")
    }
    env(partial)
    lines = check_lines()
    assert len(lines) == 12
    assert all(CHECK_LINE_RE.fullmatch(line) for line in lines)
    assert "APP_ENV: set" in lines
    assert "APP_REDIS_URL: unset" in lines
    assert "APP_KMS_REGION: unset" in lines
    joined = "\n".join(lines)
    for value in (SECRET_DB_PROD, SECRET_REDIS_PROD, "postgresql", "https://"):
        assert value not in joined


def test_check_command_cli_output_names_and_presence_only(env):
    env(PROD_ENV)
    run_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("APP_")}
    run_env.update(PROD_ENV)
    proc = subprocess.run(
        [sys.executable, "-m", "app.core.config", "check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        env=run_env,
    )
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 12
    assert lines[0] == "APP_ENV: set"
    assert lines[4] == "APP_REDIS_URL: set"
    assert all(CHECK_LINE_RE.fullmatch(line) for line in lines)
    assert SECRET_DB_PROD not in proc.stdout
    assert "postgresql" not in proc.stdout
    assert "db.internal" not in proc.stdout


def test_check_command_cli_with_unset_variables(env):
    run_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("APP_")}
    proc = subprocess.run(
        [sys.executable, "-m", "app.core.config", "check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        env=run_env,
    )
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 12
    assert all(line.endswith(": unset") for line in lines)


def test_cli_without_check_prints_usage(env, capsys):
    assert main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_get_settings_is_cached(env):
    env(PROD_ENV)
    get_settings.cache_clear()
    try:
        first = get_settings()
        second = get_settings()
        assert first is second
    finally:
        get_settings.cache_clear()
