# Database Migrations

This directory contains SQL migration scripts for the LLM Gateway database schema.

## Migration List

| Migration | Description | Status |
|-----------|-------------|--------|
| 001 | Initial schema | ✅ Integrated into init_db.sql |
| 002 | Team roles and permissions | ✅ Integrated into init_db.sql |
| 003 | team_id → group_id rename | ✅ Integrated into init_db.sql |
| 004 | Model transformation policies | ✅ Integrated into init_db.sql |
| 005 | Cost-based rate limiting + PEAK detection | ✅ Integrated into init_db.sql |
| 006 | Budget-based rate limiting | ✅ Integrated into init_db.sql |
| 007 | Model change notification trigger | ✅ Integrated into init_db.sql |
| 008 | Token usage logs analytics columns | 🆕 NEW (Worker compatibility) |

---

## Fresh Install

For new installations, use `init_db.sql` which includes all migrations:

```bash
# Using Docker
docker exec postgres psql llm_gateway < init_db.sql

# Direct connection
psql -h localhost -U postgres -d llm_gateway -f init_db.sql
```

---

## Existing Databases

For existing production databases, apply migrations incrementally:

### Migration 003: team_id → group_id Rename

**What it does:**
- Renames `team_id` → `group_id`, `team_name` → `group_name` across all tables
- Maintains backward compatibility

**Apply:**
```bash
docker exec postgres psql llm_gateway -f migrations/003_rename_team_to_group.sql
```

---

### Migration 004: Model Transformation Policies

**What it does:**
- Per-model token limits (`model_token_limits` JSONB)
- Transformation chain (`transformation_chain` JSONB)
- Model usage tracking period (daily/weekly/monthly)

**Apply:**
```bash
docker exec postgres psql llm_gateway -f migrations/004_model_transformation_policy.sql
```

**Sample policy:**
```sql
UPDATE usage_policies SET
  model_token_limits = '{"claude-opus-4": 1000000, "claude-3-5-sonnet-20241022": 5000000}'::jsonb,
  transformation_chain = '["claude-opus-4", "claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022"]'::jsonb,
  enable_model_transformation = TRUE
WHERE policy_name = 'engineering_team_policy';
```

---

### Migration 005: Cost-Based Rate Limiting + PEAK Detection

**What it does:**
- Cost limits (daily/monthly in USD)
- TTFT (Time to First Token) measurement
- PEAK state detection (4-AND condition)
- Dynamic RPM throttling during high load

**Apply:**
```bash
docker exec postgres psql llm_gateway -f migrations/005_cost_and_peak_detection.sql
```

**Features:**
- `daily_cost_limit`, `monthly_cost_limit` (DECIMAL)
- `cost_over_limit_action` (BLOCK, FALLBACK_FREE, RPM_THROTTLE)
- `enable_peak_detection` (TRUE/FALSE)
- `ttft_percentile`, `ttft_enter_sec`, `ttft_exit_sec`
- `daily_token_cap`, `peak_rpm_limit`

**Sample policy:**
```sql
UPDATE usage_policies SET
  use_daily_cost_limit = TRUE,
  daily_cost_limit = 10.0,
  use_monthly_cost_limit = TRUE,
  monthly_cost_limit = 100.0,
  cost_over_limit_action = 'FALLBACK_FREE',
  enable_peak_detection = TRUE,
  peak_time_start = '09:00',
  peak_time_end = '18:00',
  daily_token_cap = 5000000,
  peak_rpm_limit = 25
WHERE policy_name = 'engineering_team_policy';
```

---

### Migration 006: Budget-Based Rate Limiting ⭐ NEW

**What it does:**
- Soft warnings via HTTP headers (X-Budget-Warning)
- Budget-based model transformation (AUTO_TRANSFORM)
- Global budget thresholds (80% warning, 90% critical)
- Enhanced cost actions (BLOCK_WITH_SUGGESTION, AUTO_TRANSFORM)

**Apply:**
```bash
docker exec postgres psql llm_gateway -f migrations/006_budget_threshold_enhancements.sql
```

**Schema changes:**
```sql
-- Global config (applies to ALL teams)
ALTER TABLE global_config
  ADD COLUMN budget_warning_threshold_1 INT DEFAULT 80,
  ADD COLUMN budget_warning_threshold_2 INT DEFAULT 90;

-- Per-policy budget action
ALTER TABLE usage_policies
  ADD COLUMN budget_over_action VARCHAR(30) DEFAULT 'INHERIT_COST'
    CHECK (budget_over_action IN (
      'BLOCK', 'BLOCK_WITH_SUGGESTION', 'AUTO_TRANSFORM',
      'FALLBACK_FREE', 'RPM_THROTTLE', 'INHERIT_COST'
    ));
```

**Budget-aware transformation chain:**
```sql
UPDATE usage_policies SET
  budget_over_action = 'AUTO_TRANSFORM',
  transformation_chain = '[
    {"model": "claude-opus-4", "budget_threshold_pct": 50},
    {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
    {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
    {"model": "llama3.1-70b"}
  ]'::jsonb
WHERE policy_name = 'cost_aware_engineering';
```

**How it works:**
- At 60% budget: opus blocked → routes to sonnet
- At 85% budget: sonnet blocked → routes to haiku
- At 98% budget: haiku blocked → routes to llama (free)

**HTTP Headers:**
```http
X-Budget-Warning: 85
X-Budget-Status: warning
X-Budget-Daily-Spent: $8.50
X-Budget-Daily-Limit: $10.00
X-Budget-Daily-Percentage: 85.0%
```

**See also:** `IMPLEMENTATION_SUMMARY_MIGRATION_006.md`

---

### Migration 007: Model Change Notification Trigger ⭐ NEW

**What it does:**
- PostgreSQL NOTIFY trigger for real-time config.yaml rebuild
- Auto-sync integration with auto_sync_models.py listener
- Triggered on INSERT/UPDATE/DELETE of llm_models table

**Apply:**
```bash
docker exec postgres psql llm_gateway -f migrations/007_model_notify_trigger.sql
```

**Schema changes:**
```sql
-- Notification function
CREATE OR REPLACE FUNCTION notify_llm_models_changed()
RETURNS TRIGGER AS $$
BEGIN
    PERFORM pg_notify('llm_models_changed',
        json_build_object(
            'operation', TG_OP,
            'model_id', NEW.id,
            'model_name', NEW.model_name
        )::text
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Trigger
CREATE TRIGGER llm_models_notify
    AFTER INSERT OR UPDATE OR DELETE ON llm_models
    FOR EACH ROW
    EXECUTE FUNCTION notify_llm_models_changed();
```

**How it works:**
1. Admin creates/updates/deletes model via REST API
2. PostgreSQL trigger fires automatically
3. Sends NOTIFY on 'llm_models_changed' channel
4. auto_sync_models.py listener receives notification
5. Rebuilds config.yaml from database
6. Restarts LiteLLM proxy (1-2s downtime)

**Testing:**
```bash
# Terminal 1: Start listener
python config/auto_sync_models.py

# Terminal 2: Trigger change (any of these)
psql llm_gateway -c "UPDATE llm_models SET is_active = NOT is_active WHERE id = 1"
psql llm_gateway -c "NOTIFY llm_models_changed, '{\"operation\": \"MANUAL_TRIGGER\"}'"

# Terminal 1: Should see notification received
```

**Integration with Admin Dashboard:**
- All model CRUD operations automatically trigger config rebuild
- No manual intervention required
- Seamless model management workflow

---

### Migration 008: Token Usage Logs Analytics Columns

**What it does:**
- Adds analytics columns to `token_usage_logs` table
- Fixes schema mismatch with `kafka_postgres_worker.py`
- Enables rich analytics without JOINs (denormalized fields)

**Apply:**
```bash
docker exec postgres psql llm_gateway -f migrations/008_token_usage_logs_analytics_columns.sql
```

**New columns:**
- `model` VARCHAR(100) - Executed model (used by worker)
- `latency_ms` INTEGER - Request latency for performance analytics
- `group_name` VARCHAR(100) - Denormalized team name (fast queries)
- `agent_name` VARCHAR(100) - Denormalized agent name (fast queries)
- `session_id` VARCHAR(100) - Session tracking for session-based analytics
- `policy_mode` VARCHAR(50) - BLOCK, FALLBACK, RPM_THROTTLE
- `original_model` VARCHAR(100) - Original requested model (for fallback tracking)

**New indexes:**
```sql
idx_logs_session_id      -- Session-based analytics
idx_logs_policy_mode     -- Policy enforcement statistics
idx_logs_model           -- Model usage analytics
idx_logs_redirected      -- Fallback tracking
idx_logs_group_time_model -- Team dashboard queries
```

**Why this migration:**

Before Migration 008, `kafka_postgres_worker.py` would fail with:
```
ERROR: column "latency_ms" does not exist
ERROR: column "session_id" does not exist
```

After Migration 008, worker can successfully log:
- Performance metrics (latency_ms)
- Session analytics (session_id)
- Policy enforcement stats (policy_mode, original_model)
- Fast team reports (group_name, agent_name - no JOIN needed)

**Sample analytics queries:**

```sql
-- Average latency per model (last 24h)
SELECT model, AVG(latency_ms) as avg_latency_ms, COUNT(*) as requests
FROM token_usage_logs
WHERE created_at > NOW() - INTERVAL '24 hours'
GROUP BY model
ORDER BY avg_latency_ms DESC;

-- Fallback statistics (last 7 days)
SELECT
    DATE(created_at) as date,
    COUNT(*) FILTER (WHERE policy_mode = 'FALLBACK') as fallback_count,
    COUNT(*) as total_requests,
    ROUND(100.0 * COUNT(*) FILTER (WHERE policy_mode = 'FALLBACK') / COUNT(*), 2) as fallback_pct
FROM token_usage_logs
WHERE created_at > NOW() - INTERVAL '7 days'
GROUP BY DATE(created_at);

-- Team usage without JOIN (fast!)
SELECT
    group_name,
    SUM(total_tokens) as tokens,
    COUNT(*) as requests,
    AVG(latency_ms) as avg_latency
FROM token_usage_logs
WHERE created_at > NOW() - INTERVAL '24 hours'
  AND group_name IS NOT NULL
GROUP BY group_name;
```

**Compatibility:**
- Keeps existing `requested_model`, `executed_model` columns
- All new columns are nullable (no data migration needed)
- Existing queries continue to work
- Backward compatible ✅

---

## Migration Safety

All migrations use:
- `IF NOT EXISTS` clauses
- `DO $$` blocks for conditional execution
- `ON CONFLICT DO NOTHING` for data insertion
- Default values for new columns
- CHECK constraints for data integrity

**Safe to run multiple times** (idempotent) ✅

---

## Verification

After applying migrations, verify:

```sql
-- Check all columns exist
SELECT column_name, data_type, column_default
FROM information_schema.columns
WHERE table_name IN ('usage_policies', 'global_config')
ORDER BY table_name, ordinal_position;

-- Check Migration 006 columns
SELECT
  budget_warning_threshold_1,
  budget_warning_threshold_2
FROM global_config;

SELECT
  policy_name,
  budget_over_action,
  transformation_chain
FROM usage_policies
WHERE budget_over_action IS NOT NULL;
```

---

## Rollback

### Migration 006 Rollback

```sql
-- Drop new columns
ALTER TABLE global_config
  DROP COLUMN IF EXISTS budget_warning_threshold_1,
  DROP COLUMN IF EXISTS budget_warning_threshold_2;

ALTER TABLE usage_policies
  DROP COLUMN IF EXISTS budget_over_action;

-- Or restore from backup
psql llm_gateway < backup_before_migration_006.sql
```

### Migration 005 Rollback

```sql
ALTER TABLE usage_policies
  DROP COLUMN IF EXISTS use_daily_cost_limit,
  DROP COLUMN IF EXISTS use_monthly_cost_limit,
  DROP COLUMN IF EXISTS daily_cost_limit,
  DROP COLUMN IF EXISTS monthly_cost_limit,
  DROP COLUMN IF EXISTS cost_over_limit_action,
  DROP COLUMN IF EXISTS enable_peak_detection,
  DROP COLUMN IF EXISTS peak_time_start,
  DROP COLUMN IF EXISTS peak_time_end,
  DROP COLUMN IF EXISTS ttft_percentile,
  DROP COLUMN IF EXISTS ttft_enter_sec,
  DROP COLUMN IF EXISTS ttft_exit_sec,
  DROP COLUMN IF EXISTS daily_token_cap,
  DROP COLUMN IF EXISTS peak_rpm_limit,
  DROP COLUMN IF EXISTS min_ttft_samples;
```

---

## Best Practices

### Development
```bash
# 1. Reset DB completely
docker-compose -f docker-compose.dev.yml down -v
docker-compose -f docker-compose.dev.yml up -d postgres

# 2. Apply latest schema
docker exec postgres psql llm_gateway < init_db.sql
```

### Production
```bash
# 1. Backup first!
docker exec postgres pg_dump llm_gateway > backup_$(date +%Y%m%d_%H%M%S).sql

# 2. Test migration on staging
docker exec postgres-staging psql llm_gateway -f migrations/006_budget_threshold_enhancements.sql

# 3. Apply to production
docker exec postgres-prod psql llm_gateway -f migrations/006_budget_threshold_enhancements.sql

# 4. Verify
docker exec postgres-prod psql llm_gateway -c "SELECT budget_warning_threshold_1 FROM global_config;"
```

---

## Migration History

### 2026-04-16: Migration 007
- Model change notification trigger
- Auto-sync integration
- Real-time config rebuild
- Admin dashboard support

### 2026-04-15: Migration 006
- Budget-based rate limiting
- HTTP warning headers
- Budget-aware transformation
- Global thresholds

### 2026-04-10: Migration 005
- Cost-based rate limiting
- PEAK state detection
- TTFT measurement

### 2026-04-05: Migration 004
- Model transformation policies
- Per-model token limits

### 2026-03-28: Migration 003
- team_id → group_id rename
- Hierarchical group support

### 2026-03-20: Migration 002
- Team roles and permissions
- RBAC support

### 2026-03-15: Migration 001
- Initial schema
- Basic rate limiting
