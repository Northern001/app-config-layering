"""Application configuration layer (ticket S2-INFRA-017).

Single source of configuration for the membership space platform backend:

- every setting is read exclusively from ``APP_``-prefixed environment variables;
- no configuration file inside the repository is read;
- a local ``.env`` file is consulted only when ``APP_ENV=dev`` in the process
  environment (``.env`` is never committed, only ``.env.example`` is);
- ``prod`` startup validation rejects ``APP_DEBUG=true``, a wildcard in
  ``APP_CORS_ORIGINS`` and an ``APP_DATABASE_URL`` without ``sslmode=require``;
  failures list field NAMES only, never values;
- sensitive fields are ``SecretStr`` and render as ``**********`` in repr,
  print and logs;
- ``python -m app.core.config check`` prints field names and whether they are
  set, nothing else.
"""
from __future__ import annotations

import logging
import os
import sys
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Mapping

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

ENV_PREFIX = "APP_"
DOTENV_FILENAME = ".env"
MASK = "**********"


class AppEnv(str, Enum):
    DEV = "dev"
    TEST = "test"
    PROD = "prod"


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class ConfigError(RuntimeError):
    """Configuration is missing or invalid.

    Only field NAMES are carried - values are never stored on the exception.
    """

    def __init__(self, fields: list[str] | tuple[str, ...]):
        self.fields = sorted(set(fields))
        super().__init__("Invalid configuration fields: " + ", ".join(self.fields))


class Settings(BaseSettings):
    """All application settings, read from ``APP_*`` environment variables."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    env: AppEnv
    debug: bool
    log_level: LogLevel
    database_url: SecretStr
    redis_url: SecretStr
    oss_endpoint: str
    oss_bucket_media: str
    oss_bucket_exports: str
    kms_region: str
    jwt_issuer: str
    jwt_access_ttl_seconds: int = Field(gt=0)
    cors_origins: str

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        """``APP_CORS_ORIGINS`` is comma-separated; empty items are dropped."""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @model_validator(mode="after")
    def _validate_prod_rules(self) -> "Settings":
        if self.env is not AppEnv.PROD:
            return self
        bad: list[str] = []
        if self.debug:
            bad.append("APP_DEBUG")
        if "*" in self.cors_origin_list:
            bad.append("APP_CORS_ORIGINS")
        if "sslmode=require" not in self.database_url.get_secret_value():
            bad.append("APP_DATABASE_URL")
        if bad:
            raise ValueError("invalid configuration fields: " + ", ".join(bad))
        return self


def env_var_names() -> list[str]:
    """Environment variable names for every Settings field, in declaration order."""
    return [ENV_PREFIX + name.upper() for name in Settings.model_fields]


def sensitive_env_var_names() -> list[str]:
    """Environment variables whose field is a ``SecretStr``."""
    return [
        ENV_PREFIX + name.upper()
        for name, field in Settings.model_fields.items()
        if "SecretStr" in str(field.annotation)
    ]


def _dotenv_enabled(environ: Mapping[str, str]) -> bool:
    """A ``.env`` file is loaded only when the process environment says ``APP_ENV=dev``."""
    return str(environ.get("APP_ENV", "")).strip().lower() == "dev"


def _extract_bad_fields(exc: ValidationError) -> list[str]:
    """Map pydantic errors to environment variable names, never values."""
    names: list[str] = []
    for err in exc.errors():
        loc = err.get("loc") or ()
        if loc:
            names.append(ENV_PREFIX + str(loc[0]).upper())
            continue
        msg = str(err.get("msg") or "")
        marker = "invalid configuration fields:"
        if marker in msg:
            tail = msg.split(marker, 1)[1]
            names.extend(part.strip() for part in tail.split(",") if part.strip())
        else:
            names.append("APP_ENV")
    return names


def load_settings(env_file: str | os.PathLike[str] | None = DOTENV_FILENAME) -> Settings:
    """Build ``Settings`` from the environment.

    Raises ``ConfigError`` listing field names only when anything is missing
    or invalid. The ``.env`` file is read only when ``APP_ENV=dev``.
    """
    use_dotenv = _dotenv_enabled(os.environ)
    source = env_file if (use_dotenv and env_file is not None) else None
    try:
        return Settings(_env_file=source)
    except ValidationError as exc:
        fields = _extract_bad_fields(exc)
        names = ", ".join(sorted(set(fields)))
        logger.error("Configuration validation failed: %s", names)
        raise ConfigError(fields) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide cached settings (call ``get_settings.cache_clear()`` to reload)."""
    return load_settings()


def check_lines(environ: Mapping[str, str] | None = None) -> list[str]:
    """One line per field: ``APP_X: set`` or ``APP_X: unset`` - names only."""
    env = os.environ if environ is None else environ
    values: dict[str, object] = {}
    if _dotenv_enabled(env):
        from dotenv import dotenv_values

        for key, value in dotenv_values(DOTENV_FILENAME).items():
            values[str(key).upper()] = value
    for key, value in env.items():
        values[str(key).upper()] = value
    lines: list[str] = []
    for name in env_var_names():
        value = values.get(name)
        is_set = value is not None and str(value).strip() != ""
        lines.append(f"{name}: {'set' if is_set else 'unset'}")
    return lines


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["check"]:
        for line in check_lines():
            print(line)
        return 0
    print("usage: python -m app.core.config check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
