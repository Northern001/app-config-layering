# Environment variables (`APP_*`)

All configuration of the backend is read **exclusively from environment variables**
prefixed with `APP_`. No configuration file inside the repository is read.

- A local `.env` file is permitted for development, but it is loaded **only when the
  process environment has `APP_ENV=dev`**. For `test` and `prod` the `.env` file is
  ignored, even if present.
- `.env` is never committed to the repository - only `.env.example` is.
- Every value below is fictional; no real host, account or secret is documented.
- The one-to-one correspondence between this file and the `Settings` fields is
  verified by `scripts/check_env_docs.py` (`APP_` + upper-cased field name).

## Variable inventory

| Variable | Meaning | Example (fictional) | dev | test | prod | Sensitive | Source |
|---|---|---|---|---|---|---|---|
| `APP_ENV` | Deployment environment selector; one of `dev`, `test`, `prod` | `dev` | `dev` | `test` | `prod` | No | Environment variable (set by the orchestrator / CI per environment) |
| `APP_DEBUG` | Debug mode switch (`true` / `false`); strict boolean | `false` | `true` | `false` | `false` - must be false, otherwise startup fails | No | Environment variable |
| `APP_LOG_LEVEL` | Log level, one of `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` (case-insensitive) | `INFO` | `DEBUG` | `INFO` | `INFO` | No | Environment variable |
| `APP_DATABASE_URL` | PostgreSQL 16 connection string; in prod it must contain `sslmode=require` | `postgresql+psycopg://app_user:local-only-password@localhost:5432/member_space` | `postgresql+psycopg://app_user:local-only-password@localhost:5432/member_space` | `postgresql+psycopg://app_user:test-only-password@localhost:5432/member_space_test` | `postgresql+psycopg://app_user:<secret-from-credential-service>@db.internal:5432/member_space?sslmode=require` | Yes (`SecretStr`, shown as `**********`) | Credential service in prod; environment variable in dev / test |
| `APP_REDIS_URL` | Redis connection string | `redis://localhost:6379/0` | `redis://localhost:6379/0` | `redis://localhost:6379/1` | `rediss://redis.internal:6379/0` (TLS) | Yes (`SecretStr`, shown as `**********`) | Credential service in prod; environment variable in dev / test |
| `APP_OSS_ENDPOINT` | Object storage (OSS) endpoint URL | `https://oss-cn-hangzhou.example.invalid` | `https://oss-cn-hangzhou.example.invalid` | `https://oss-cn-hangzhou.example.invalid` | `https://oss-cn-hangzhou.example.invalid` | No | Environment variable |
| `APP_OSS_BUCKET_MEDIA` | Bucket name for member-uploaded media | `member-space-media-dev` | `member-space-media-dev` | `member-space-media-test` | `member-space-media-prod` | No | Environment variable |
| `APP_OSS_BUCKET_EXPORTS` | Bucket name for generated export files | `member-space-exports-dev` | `member-space-exports-dev` | `member-space-exports-test` | `member-space-exports-prod` | No | Environment variable |
| `APP_KMS_REGION` | Region of the key-management service used for encryption | `cn-hangzhou` | `cn-hangzhou` | `cn-hangzhou` | `cn-hangzhou` | No | Environment variable |
| `APP_JWT_ISSUER` | `iss` claim written into and expected from access tokens | `https://auth.dev.member-space.example.invalid` | `https://auth.dev.member-space.example.invalid` | `https://auth.test.member-space.example.invalid` | `https://auth.member-space.example.invalid` | No | Environment variable |
| `APP_JWT_ACCESS_TTL_SECONDS` | Access-token lifetime in seconds; positive integer (`> 0`) | `1800` | `86400` | `1800` | `900` | No | Environment variable |
| `APP_CORS_ORIGINS` | Comma-separated list of allowed browser origins; `*` is rejected in prod | `http://localhost:5173,http://localhost:3000` | `http://localhost:5173,http://localhost:3000` | `https://test.member-space.example.invalid` | `https://app.member-space.example.invalid,https://admin.member-space.example.invalid` | No | Environment variable |

## Three-environment differences at a glance

| Aspect | dev | test | prod |
|---|---|---|---|
| Where values come from | `.env` file (loaded because `APP_ENV=dev`) + environment | environment variables only (`.env` ignored) | environment variables / credential service only (`.env` ignored) |
| `APP_DEBUG` | `true` allowed | `true` allowed | `false` required, otherwise startup fails |
| `APP_CORS_ORIGINS` | localhost origins | test origin | explicit HTTPS origins; `*` (or any item equal to `*`) fails startup |
| `APP_DATABASE_URL` | localhost, no TLS needed | local test database, no TLS needed | must contain `sslmode=require`, otherwise startup fails |
| `APP_JWT_ACCESS_TTL_SECONDS` | long (86400) for convenience | 1800 | short (900) |
| Secrets (`APP_DATABASE_URL`, `APP_REDIS_URL`) | literal local values | literal test values | injected from the credential service; masked as `**********` in repr / print / logs |

## Startup validation and failure output

`load_settings()` raises `ConfigError` when any required variable is missing or invalid.
The error message and the logged line list **field names only** - for example
`Configuration validation failed: APP_CORS_ORIGINS, APP_DATABASE_URL, APP_DEBUG` -
and never contain the offending values.

## Checking presence only

```
python -m app.core.config check
```

prints one line per variable (`APP_ENV: set` / `APP_DATABASE_URL: unset`) and never
prints a value.
