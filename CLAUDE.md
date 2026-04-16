# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Enterprise LLM Gateway that proxies requests to multiple LLM providers (Anthropic, OpenAI, DeepSeek) with JWT/API Key auth, hierarchical rate limiting, and async logging. Built for 10,000 concurrent users at 800+ TPS. Designed for coding agents (Roo Code, Cline, Claude Code, Continue).

## Build & Run

Three Docker Compose environments exist, each with isolated ports to avoid conflicts:

| File | Purpose | Auth Port | LiteLLM Port | PostgreSQL | Redis |
|------|---------|-----------|--------------|------------|-------|
| `docker-compose.dev.yml` | **Dev (recommended)** | 8001 | 4001 | 5435 | 6380 |
| `docker-compose.yml` | Full prod stack | 8000 | 4000 | 5432 | 6379 |
| `docker-compose.test.yml` | CI/minimal tests | 8002 | 4002 | 5433 | 6381 |

```bash
# Setup: copy .env.example → .env.dev (or .env for prod) and set API keys
cp .env.example .env.dev

# Dev environment (recommended — ~4GB RAM, all core services)
docker-compose -f docker-compose.dev.yml --env-file .env.dev up -d

# With UI tools (Redis Commander :8082, pgAdmin :8083, Kafka UI :8084)
docker-compose -f docker-compose.dev.yml --env-file .env.dev --profile ui up -d

# Full production stack (17 containers, ~8GB RAM)
docker-compose up -d
```

## Testing

```bash
# Unit tests (~51 tests, no dependencies, <1s)
pytest tests/unit/ -v

# Integration tests (requires Docker services)
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
pytest tests/integration/ -v

# By marker
pytest tests/ -m auth -v
pytest tests/ -m rate_limit -v

# Single test
pytest tests/unit/test_ratelimit_logic.py::TestClassName::test_method -v
```

**Markers**: `unit`, `integration`, `e2e`, `slow`, `auth`, `rate_limit`, `policy`, `monitoring`, `api`, `analytics`

## Architecture

### Request Flow

```
Client → LiteLLM Proxy (4000) → LLM Provider
              │
              ├─ async_pre_call_hook: Redis auth + rate limit (<10ms)
              │   └─ Cold start: SETNX lock → PostgreSQL (150ms timeout) → Redis cache
              │
              └─ async_log_success_event: stdout JSON → Vector → Kafka
                                                          ├─ PostgreSQL (billing, batch=100)
                                                          └─ ClickHouse (analytics, batch=1000)
```

**Key design principle**: Sync path is Redis-only (<10ms). PostgreSQL is never in the hot path — only cold start fallback. Logging is async via stdout → Vector → Kafka (never direct DB writes from proxy).

### Core Files

- **`custom_callback.py`** (~1300 lines): Central rate limiting and auth logic. Class `EnterpriseTokenLoggerEnhanced` extends LiteLLM's `CustomLogger`. Contains `async_pre_call_hook` (auth + rate check) and `async_log_success_event` (token deduction + logging).
- **`redis_manager.py`**: `EnterpriseRedisManager` — supports standalone + cluster modes. Handles atomic ops, connection pooling (500), staggered expiration (23:50-23:59) to prevent thundering herd.
- **`database.py`**: `EnterpriseDatabaseManager` — cold start only. Pool min=20/max=150, 150ms timeout. Uses distributed locks (SETNX) for safe initialization.
- **`litellm_jwt_auth.py`**: `JWTAuthenticator` — JWKS caching with LRU (10K), RS256 verification, 24h cache.
- **`config.yaml`**: LiteLLM model list and proxy configuration.
- **`vector.yaml`**: Log routing pipeline (stdout → Kafka/Elasticsearch/ClickHouse/S3).

### Auth Service (`auth_service/`)

FastAPI app (entry point: `app.py`) with routers: `auth.py` (login/logout), `admin.py` (policy management), `keys.py` (API key CRUD), `device_flow.py` (OAuth 2.0 Device Flow), `jwks.py` (public keys), `models_admin.py` (model CRUD API), `admin_dashboard.py` (admin UI). Services layer in `services/`, models in `models/`. Supports SSO via OpenID Connect (Keycloak, Okta, Google, Azure AD) — set `SSO_MOCK=true` for local dev.

**Admin Dashboard** (`/admin/dashboard`): Web UI for model/policy management. DataTables.js-based interface with auto-sync config.yaml via PostgreSQL NOTIFY trigger (Migration 007). REST API at `/api/v1/admin/models` (7 endpoints). See `docs/ADMIN_DASHBOARD.md`.

### Workers (`workers/`)

Kafka consumers: `kafka_postgres_worker.py` (billing, batch=100, `llm_usage` events only) and `kafka_clickhouse_worker.py` (analytics, batch=1000, all event types). K8s HPA scales 2-20 replicas.

### Rate Limiting

**Hierarchy** (most specific wins): Agent → Team → User → Global policy.

**Modes**: `BLOCK` (429), `FALLBACK` (switch to cheaper model), `RPM_THROTTLE` (N requests/minute after daily limit).

**Redis keys**: `bucket:{user_id}:{YYYYMMDD}` (daily tokens), `rpm:{user_id}:{YYYYMMDDHHMM}` (RPM counter), `auth:api_key:{sha256}` (key→user lookup).

### Database Schema

Key tables in `init_db.sql` and `migrations/`: `usage_policies`, `teams` (with `allowed_models` JSONB), `users` (with `team_id`, `role`), `agents` (with policy override), `token_usage_logs`, `global_config`, `llm_models` (with NOTIFY trigger for auto-sync).

## Key Conventions

- **Fail-open**: If Redis/DB is unavailable, requests are allowed (not blocked). Timeouts: Redis 200ms, PostgreSQL 150ms.
- **Async-first**: All I/O uses `async/await`.
- **No direct DB writes in hot path**: All logging goes through Kafka.
- **Tests**: Unit tests use pure mocks (no real services). Integration tests use Docker. Fixtures in `tests/conftest.py`.
- **JWT payload** includes: `sub` (user_id), `team_id`, `team_name`, `role`, `allowed_models`, `exp`.

### Tools (`tools/`)

Operational utilities: `locustfile.py` (load testing), `warmup_cron.py` (service warmup for K8s CronJob), `fallback_monitor.py` (monitoring), `monthly_cost_report.py` (billing), `hash_api_key.py` (key hashing), `batch_worker.py` (batch processing).

### ClickHouse Dev Scripts (`scripts/`)

Development scripts for ClickHouse environment management:
- **`reset_clickhouse_dev`** (.sh/.bat): Complete reset (delete volume, restart container)
- **`verify_clickhouse_schema`** (.sh/.bat): Validate schema (check group_id migration, warn if team_id exists)
- **`insert_clickhouse_test_data`** (.sh/.bat): Insert sample data (9 records: llm_usage_logs, session_events, audit_events, code_activity)

Usage: See [scripts/README_CLICKHOUSE_DEV.md](scripts/README_CLICKHOUSE_DEV.md)

## Deployment

- **Dev/Staging**: `docker-compose.dev.yml` (recommended) or `docker-compose.yml`
- **Production K8s**: Manifests in `k8s/` — includes Redis Cluster (6-node), Kafka (Strimzi), workers HPA, warmup CronJob.
- **Scripts**: `scripts/` has Windows batch files (`start.bat`, `test.bat`, `setup.bat`, `check.bat`) and bash scripts (`generate_jwt_keys.sh`, `deploy-workers.sh`).
- **ClickHouse Dev Tools**: `reset_clickhouse_dev`, `verify_clickhouse_schema`, `insert_clickhouse_test_data` (cross-platform .sh/.bat) — see `scripts/README_CLICKHOUSE_DEV.md`
- **JWT keys**: Generate with `./scripts/generate_jwt_keys.sh` (RS256 asymmetric).
