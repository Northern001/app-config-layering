# app-config-layering

Backend application-configuration layer for the membership space platform
(ticket S2-INFRA-017): a single `pydantic-settings` `Settings` class that reads
all configuration from `APP_*` environment variables, enforces production
startup rules, masks secrets, and ships a presence-only `check` command plus a
per-variable environment inventory verified against the code.

## Layout

```
app/
  core/
    config.py              Settings, AppEnv, LogLevel, ConfigError,
                           load_settings(), get_settings(), `check` command
tests/
  test_config.py           pytest suite (28 tests)
docs/
  env-vars.md              variable inventory: meaning, fictional example,
                           dev/test/prod differences, sensitive, source
scripts/
  check_env_docs.py        verifies docs/env-vars.md <-> Settings one-to-one
.env.example               all 12 APP_* variables with fictional examples
requirements.txt           pydantic, pydantic-settings, python-dotenv, pytest
evidence/                  raw outputs produced by the commands below
```

## Quickstart

```bash
python -m venv .venv
pip install -r requirements.txt

pytest -q                              # 28 passed
python scripts/check_env_docs.py       # RESULT: PASS
python -m app.core.config check        # APP_ENV: set / APP_*: unset lines only
```

## How configuration is loaded

- Every setting comes from an environment variable prefixed `APP_`
  (`APP_` + upper-cased field name, e.g. `APP_DATABASE_URL`).
- No configuration file inside the repository is read (`env_file=None` in the
  model config; only `.env` may ever be used, see below).
- A local `.env` file is consulted **only when the process environment has
  `APP_ENV=dev`**. For `test` and `prod` the `.env` file is ignored even if it
  exists; if `APP_ENV` is unset, `.env` is not loaded either.
- `.env` is not committed (`.gitignore`); only `.env.example` is committed.
- `load_settings()` builds a fresh `Settings`; `get_settings()` is a cached
  process-wide accessor (`get_settings.cache_clear()` reloads).

### Fields (12)

| Field | Env variable | Type / rule |
|---|---|---|
| `env` | `APP_ENV` | enum `dev` / `test` / `prod` |
| `debug` | `APP_DEBUG` | `bool`; must be `false` in prod |
| `log_level` | `APP_LOG_LEVEL` | enum `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` (case-insensitive) |
| `database_url` | `APP_DATABASE_URL` | `SecretStr`; must contain `sslmode=require` in prod |
| `redis_url` | `APP_REDIS_URL` | `SecretStr` |
| `oss_endpoint` | `APP_OSS_ENDPOINT` | `str` |
| `oss_bucket_media` | `APP_OSS_BUCKET_MEDIA` | `str` |
| `oss_bucket_exports` | `APP_OSS_BUCKET_EXPORTS` | `str` |
| `kms_region` | `APP_KMS_REGION` | `str` |
| `jwt_issuer` | `APP_JWT_ISSUER` | `str` |
| `jwt_access_ttl_seconds` | `APP_JWT_ACCESS_TTL_SECONDS` | `int > 0` |
| `cors_origins` | `APP_CORS_ORIGINS` | comma-separated `str`; `*` item rejected in prod; `cors_origin_list` property exposes the parsed list |

### Production startup rules

When `APP_ENV=prod`, `Settings` validation fails (startup aborts) if any of:

| Rule | Failure case | Reported field |
|---|---|---|
| `APP_DEBUG` must be `false` | `APP_DEBUG=true` | `APP_DEBUG` |
| `APP_CORS_ORIGINS` must not contain `*` | `*,https://app.example` | `APP_CORS_ORIGINS` |
| `APP_DATABASE_URL` must include `sslmode=require` | `...?sslmode=disable` | `APP_DATABASE_URL` |

On failure `load_settings()` logs and raises `ConfigError` whose message lists
**field names only** - e.g. `Invalid configuration fields: APP_DEBUG` - never
the offending values. Missing required variables and type/enum errors are
reported the same way (field names only).

### Secrets

`APP_DATABASE_URL` and `APP_REDIS_URL` are `SecretStr`. `print(settings)`,
`repr(settings)` and log lines show them as `**********`; the real value is only
reachable through `.get_secret_value()`.

### `check` command

```bash
python -m app.core.config check
```

prints one line per field and nothing else:

```
APP_ENV: set
APP_DEBUG: set
APP_LOG_LEVEL: set
APP_DATABASE_URL: set
APP_REDIS_URL: unset
...
```

## Acceptance criteria mapping

| # | Criterion | Implementation | Tests |
|---|---|---|---|
| 1 | pytest covers the three prod startup failure cases (APP_DEBUG=true, CORS containing `*`, missing `sslmode=require`) and all pass | `Settings._validate_prod_rules` in `app/core/config.py` | `test_prod_debug_true_fails`, `test_prod_cors_wildcard_fails`, `test_prod_database_without_sslmode_require_fails` |
| 2 | Startup failure logs contain only field names, not values | `load_settings()` + `ConfigError`; `_extract_bad_fields` maps pydantic errors to env-var names | `test_failure_logs_contain_only_field_names_not_values`, `test_missing_fields_are_reported_by_name`, `test_invalid_enum_and_type_reported_without_values` |
| 3 | Sensitive fields in `print(settings)` show `**********` | `SecretStr` for `database_url` / `redis_url` | `test_sensitive_fields_print_as_masked`, `test_settings_logged_object_masks_secrets` |
| 4 | A script verifies one-to-one correspondence between `docs/env-vars.md` and `Settings` fields | `scripts/check_env_docs.py` | `test_env_docs_match_settings_one_to_one`, `test_env_docs_checker_detects_missing_and_doc_only_rows` |

## Evidence (`evidence/`)

- `pytest_output.txt` - `pytest -v` full run: **28 passed**.
- `prod_failure_demo.txt` - full stderr of the three prod startup failures
  (log line + `ConfigError` name the field only; no secret value appears).
- `check_output.txt` - `python -m app.core.config check` output: field names and
  `set` / `unset` only (two variables deliberately left unset).
- `env_docs_check.txt` - `python scripts/check_env_docs.py`: 12 fields == 12
  documented rows, Sensitive column matches `SecretStr`, `RESULT: PASS`.

## Integration notes

```python
from app.core.config import get_settings

settings = get_settings()   # call once during app startup; let ConfigError abort boot
```

- Other tickets depend on this module only through `get_settings()` (documented
  integration point); no other module is modified here.
- `APP_CORS_ORIGINS` is parsed through `settings.cors_origin_list` rather than
  the raw string.
- No third-party SDK is introduced; only `pydantic` / `pydantic-settings`
  (plus `python-dotenv`, pulled in by `pydantic-settings`).
