-- ============================================================================
-- Migration 008: Token Usage Logs Analytics Columns
-- ============================================================================
-- Purpose: Add missing columns for analytics and monitoring
--
-- Background:
--   kafka_postgres_worker.py logs events with rich metadata (session_id,
--   latency, policy_mode, etc.) but token_usage_logs table was missing
--   these columns, causing worker failures.
--
-- Changes:
--   1. Add model column (single field for executed model)
--   2. Add latency_ms for performance analytics
--   3. Add denormalized names (group_name, agent_name) for fast queries
--   4. Add session_id for session-based analytics
--   5. Add policy tracking (policy_mode, original_model)
--
-- Note: Keeps existing requested_model/executed_model for compatibility
--
-- Author: LLM Gateway Team
-- Date: 2026-04-16
-- ============================================================================

-- ============================================================================
-- Step 1: Drop NOT NULL constraints from legacy columns
-- ============================================================================

DO $$
BEGIN
    -- Make requested_model nullable (worker doesn't populate it)
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs'
          AND column_name = 'requested_model'
          AND is_nullable = 'NO'
    ) THEN
        ALTER TABLE token_usage_logs ALTER COLUMN requested_model DROP NOT NULL;
        RAISE NOTICE 'Migration 008: requested_model is now NULLABLE';
    END IF;

    -- Make executed_model nullable (worker doesn't populate it)
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs'
          AND column_name = 'executed_model'
          AND is_nullable = 'NO'
    ) THEN
        ALTER TABLE token_usage_logs ALTER COLUMN executed_model DROP NOT NULL;
        RAISE NOTICE 'Migration 008: executed_model is now NULLABLE';
    END IF;

END $$;

COMMENT ON COLUMN token_usage_logs.requested_model IS
    'Legacy: Original requested model (same as original_model in new schema).
     Now NULLABLE - worker uses original_model instead.';

COMMENT ON COLUMN token_usage_logs.executed_model IS
    'Legacy: Actually executed model (same as model in new schema).
     Now NULLABLE - worker uses model instead.';

-- ============================================================================
-- Step 2: Add new columns
-- ============================================================================

DO $$
BEGIN
    -- Add model column (executed model, used by worker)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'model'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN model VARCHAR(100);
        COMMENT ON COLUMN token_usage_logs.model IS
            'Executed model name (used by kafka_postgres_worker).
             Same as executed_model, kept for worker compatibility.';
    END IF;

    -- Add latency tracking
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'latency_ms'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN latency_ms INTEGER;
        COMMENT ON COLUMN token_usage_logs.latency_ms IS
            'Request latency in milliseconds (for performance analytics)';
    END IF;

    -- Add denormalized group_name (faster queries, no JOIN)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'group_name'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN group_name VARCHAR(100);
        COMMENT ON COLUMN token_usage_logs.group_name IS
            'Denormalized group name (team_name from metadata).
             Allows analytics without JOIN to groups table.';
    END IF;

    -- Add denormalized agent_name
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'agent_name'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN agent_name VARCHAR(100);
        COMMENT ON COLUMN token_usage_logs.agent_name IS
            'Denormalized agent name. Allows analytics without JOIN to agents table.';
    END IF;

    -- Add session tracking
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'session_id'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN session_id VARCHAR(100);
        COMMENT ON COLUMN token_usage_logs.session_id IS
            'Client session ID (for session-based usage analytics)';
    END IF;

    -- Add policy mode tracking
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'policy_mode'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN policy_mode VARCHAR(50);
        COMMENT ON COLUMN token_usage_logs.policy_mode IS
            'Policy enforcement mode: BLOCK, FALLBACK, RPM_THROTTLE, or NULL (normal)';
    END IF;

    -- Add original_model for fallback tracking
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'original_model'
    ) THEN
        ALTER TABLE token_usage_logs ADD COLUMN original_model VARCHAR(100);
        COMMENT ON COLUMN token_usage_logs.original_model IS
            'Original requested model (when is_redirected=true due to FALLBACK policy)';
    END IF;

    RAISE NOTICE 'Migration 008: Columns added successfully';

EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'Migration 008 error: %', SQLERRM;
        RAISE;
END $$;

-- ============================================================================
-- Step 3: Backfill model column from executed_model (existing data)
-- ============================================================================

DO $$
DECLARE
    row_count INTEGER;
BEGIN
    -- Copy executed_model → model for existing rows
    UPDATE token_usage_logs
    SET model = executed_model
    WHERE model IS NULL AND executed_model IS NOT NULL;

    GET DIAGNOSTICS row_count = ROW_COUNT;
    RAISE NOTICE 'Migration 008: Backfilled % rows (model ← executed_model)', row_count;

EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'Migration 008 backfill error: %', SQLERRM;
        -- Non-critical, continue
END $$;

-- ============================================================================
-- Step 4: Create indexes for analytics queries
-- ============================================================================

-- Session-based analytics
CREATE INDEX IF NOT EXISTS idx_logs_session_id
    ON token_usage_logs(session_id)
    WHERE session_id IS NOT NULL;

-- Policy mode analytics (fallback/throttle statistics)
CREATE INDEX IF NOT EXISTS idx_logs_policy_mode
    ON token_usage_logs(policy_mode)
    WHERE policy_mode IS NOT NULL;

-- Model usage analytics
CREATE INDEX IF NOT EXISTS idx_logs_model
    ON token_usage_logs(model);

-- Redirected requests (fallback tracking)
CREATE INDEX IF NOT EXISTS idx_logs_redirected
    ON token_usage_logs(is_redirected, original_model)
    WHERE is_redirected = TRUE;

-- Composite index for common query pattern: group + time range
CREATE INDEX IF NOT EXISTS idx_logs_group_time_model
    ON token_usage_logs(group_id, created_at DESC, model);

COMMENT ON INDEX idx_logs_session_id IS
    'Session-based analytics (requests per session, session duration)';

COMMENT ON INDEX idx_logs_policy_mode IS
    'Policy enforcement statistics (FALLBACK/RPM_THROTTLE occurrences)';

COMMENT ON INDEX idx_logs_model IS
    'Model usage analytics (tokens per model, cost per model)';

COMMENT ON INDEX idx_logs_redirected IS
    'Fallback tracking (original_model → executed_model redirects)';

COMMENT ON INDEX idx_logs_group_time_model IS
    'Optimized for team dashboards (group usage by model over time)';

-- ============================================================================
-- Step 5: Update table comment
-- ============================================================================

COMMENT ON TABLE token_usage_logs IS
'LLM request logs with rich analytics metadata.

Schema Evolution:
- Migration 003: team_id → group_id (hierarchical groups)
- Migration 008: Added analytics columns (latency_ms, session_id, policy_mode, etc.)

Column Strategy:
- FKs (group_id, agent_id): For data integrity
- Denormalized (group_name, agent_name): For fast analytics queries without JOINs
- Model fields:
  * requested_model: Original user request (legacy, may differ from executed)
  * executed_model: Actual model used (legacy)
  * model: Current field used by workers (same as executed_model)

Analytics Use Cases:
- Performance: latency_ms per model/group
- Sessions: token usage per session_id
- Policy impact: fallback/throttle rates via policy_mode
- Cost attribution: group_name for team billing reports';

-- ============================================================================
-- Verification Queries
-- ============================================================================

-- Show new schema
DO $$
DECLARE
    col_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO col_count
    FROM information_schema.columns
    WHERE table_name = 'token_usage_logs';

    RAISE NOTICE 'Migration 008 complete: token_usage_logs now has % columns', col_count;
END $$;

-- ============================================================================
-- Sample Analytics Queries (for reference)
-- ============================================================================

-- Query 1: Average latency per model
-- SELECT model, AVG(latency_ms) as avg_latency_ms, COUNT(*) as requests
-- FROM token_usage_logs
-- WHERE created_at > NOW() - INTERVAL '24 hours'
-- GROUP BY model
-- ORDER BY avg_latency_ms DESC;

-- Query 2: Session usage summary
-- SELECT session_id, COUNT(*) as requests, SUM(total_tokens) as tokens
-- FROM token_usage_logs
-- WHERE session_id IS NOT NULL
-- GROUP BY session_id
-- ORDER BY tokens DESC
-- LIMIT 10;

-- Query 3: Fallback statistics
-- SELECT
--     DATE(created_at) as date,
--     COUNT(*) FILTER (WHERE policy_mode = 'FALLBACK') as fallback_count,
--     COUNT(*) as total_requests,
--     ROUND(100.0 * COUNT(*) FILTER (WHERE policy_mode = 'FALLBACK') / COUNT(*), 2) as fallback_pct
-- FROM token_usage_logs
-- WHERE created_at > NOW() - INTERVAL '7 days'
-- GROUP BY DATE(created_at)
-- ORDER BY date DESC;

-- Query 4: Team usage without JOIN
-- SELECT
--     group_name,
--     SUM(total_tokens) as tokens,
--     COUNT(*) as requests,
--     AVG(latency_ms) as avg_latency
-- FROM token_usage_logs
-- WHERE created_at > NOW() - INTERVAL '24 hours'
--   AND group_name IS NOT NULL
-- GROUP BY group_name
-- ORDER BY tokens DESC;

-- ============================================================================
-- End of Migration 008
-- ============================================================================
