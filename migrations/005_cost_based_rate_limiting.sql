-- Migration 005: Cost-Based Rate Limiting
--
-- Adds real-time cost tracking and limits parallel to token limits
--
-- Features:
-- 1. Daily/monthly cost limits in USD
-- 2. Cost-aware fallback to free models (FALLBACK_FREE)
-- 3. Independent cost_over_limit_action
-- 4. Backward compatible (all defaults to NULL/FALSE)

-- ============================================================================
-- Add Cost Tracking Columns to usage_policies
-- ============================================================================

DO $$
BEGIN
    -- daily_cost_limit: Daily cost limit in USD
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'daily_cost_limit'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN daily_cost_limit DECIMAL(10,4) DEFAULT NULL;

        COMMENT ON COLUMN usage_policies.daily_cost_limit IS
            'Daily cost limit in USD. NULL = no cost limit. Example: 100.0000 = $100/day';
    END IF;

    -- monthly_cost_limit: Monthly cost limit in USD
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'monthly_cost_limit'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN monthly_cost_limit DECIMAL(10,4) DEFAULT NULL;

        COMMENT ON COLUMN usage_policies.monthly_cost_limit IS
            'Monthly cost limit in USD. NULL = no cost limit. Example: 1000.0000 = $1000/month';
    END IF;

    -- use_daily_cost_limit: Enable daily cost limit enforcement
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'use_daily_cost_limit'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN use_daily_cost_limit BOOLEAN DEFAULT FALSE;

        COMMENT ON COLUMN usage_policies.use_daily_cost_limit IS
            'Enable daily cost limit enforcement. Default: FALSE (disabled)';
    END IF;

    -- use_monthly_cost_limit: Enable monthly cost limit enforcement
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'use_monthly_cost_limit'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN use_monthly_cost_limit BOOLEAN DEFAULT FALSE;

        COMMENT ON COLUMN usage_policies.use_monthly_cost_limit IS
            'Enable monthly cost limit enforcement. Default: FALSE (disabled)';
    END IF;

    -- cost_over_limit_action: Action when cost limit exceeded
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'cost_over_limit_action'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN cost_over_limit_action VARCHAR(20) DEFAULT 'INHERIT_TOKEN'
            CHECK (cost_over_limit_action IN ('BLOCK', 'FALLBACK_FREE', 'RPM_THROTTLE', 'INHERIT_TOKEN'));

        COMMENT ON COLUMN usage_policies.cost_over_limit_action IS
            'Action when cost limit exceeded:
            - BLOCK: Return 429 error
            - FALLBACK_FREE: Switch to free models (llama3.1-8b, llama3.1-70b, mistral-7b)
            - RPM_THROTTLE: Rate limit to N requests/minute
            - INHERIT_TOKEN: Use same action as token over_limit_action
            Default: INHERIT_TOKEN';
    END IF;

    -- ========================================================================
    -- PEAK/NORMAL Dynamic Policy (TTFT-based)
    -- ========================================================================

    -- peak_time_start: PEAK evaluation start time (HH:MM)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'peak_time_start'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN peak_time_start VARCHAR(5) DEFAULT '00:00';

        COMMENT ON COLUMN usage_policies.peak_time_start IS
            'PEAK evaluation start time in KST (HH:MM). "00:00" = disabled (24/7 evaluation)';
    END IF;

    -- peak_time_end: PEAK evaluation end time (HH:MM)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'peak_time_end'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN peak_time_end VARCHAR(5) DEFAULT '00:00';

        COMMENT ON COLUMN usage_policies.peak_time_end IS
            'PEAK evaluation end time in KST (HH:MM). If start == end, time control disabled';
    END IF;

    -- ttft_percentile: TTFT percentile for PEAK detection (0-100)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'ttft_percentile'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN ttft_percentile INT DEFAULT 75
            CHECK (ttft_percentile >= 0 AND ttft_percentile <= 100);

        COMMENT ON COLUMN usage_policies.ttft_percentile IS
            'TTFT percentile for PEAK detection (0-100). Default: 75 (p75)';
    END IF;

    -- ttft_enter_sec: PEAK entry threshold (seconds)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'ttft_enter_sec'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN ttft_enter_sec FLOAT DEFAULT 5.0;

        COMMENT ON COLUMN usage_policies.ttft_enter_sec IS
            'PEAK entry TTFT threshold in seconds. If p-tile >= this value, enter PEAK state. Default: 5.0s';
    END IF;

    -- ttft_exit_sec: PEAK exit threshold (seconds, must be < ttft_enter_sec)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'ttft_exit_sec'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN ttft_exit_sec FLOAT DEFAULT 2.0;

        COMMENT ON COLUMN usage_policies.ttft_exit_sec IS
            'PEAK exit TTFT threshold in seconds. If p-tile <= this value, exit PEAK state. Must be < ttft_enter_sec (hysteresis). Default: 2.0s';
    END IF;

    -- Add CHECK constraint for hysteresis
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conname = 'usage_policies_ttft_hysteresis_check'
        ) THEN
            ALTER TABLE usage_policies ADD CONSTRAINT usage_policies_ttft_hysteresis_check
                CHECK (ttft_exit_sec < ttft_enter_sec);
        END IF;
    END $$;

    -- daily_token_cap: Daily token threshold for PEAK candidacy
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'daily_token_cap'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN daily_token_cap BIGINT DEFAULT NULL;

        COMMENT ON COLUMN usage_policies.daily_token_cap IS
            'Daily token threshold for PEAK candidacy. Different from daily_token_limit:
            - daily_token_cap: PEAK entry condition
            - daily_token_limit: Hard block/fallback condition
            NULL = no token cap check for PEAK';
    END IF;

    -- peak_rpm_limit: RPM limit when in PEAK state
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'peak_rpm_limit'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN peak_rpm_limit INT DEFAULT 25;

        COMMENT ON COLUMN usage_policies.peak_rpm_limit IS
            'Requests per minute limit when in PEAK state. Default: 25 RPM';
    END IF;

    -- min_ttft_samples: Minimum TTFT samples for evaluation
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'min_ttft_samples'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN min_ttft_samples INT DEFAULT 10;

        COMMENT ON COLUMN usage_policies.min_ttft_samples IS
            'Minimum TTFT samples required for percentile calculation. If insufficient, skip PEAK evaluation. Default: 10';
    END IF;

    -- enable_peak_detection: Enable PEAK/NORMAL dynamic policy
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'enable_peak_detection'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN enable_peak_detection BOOLEAN DEFAULT FALSE;

        COMMENT ON COLUMN usage_policies.enable_peak_detection IS
            'Enable PEAK/NORMAL dynamic rate limiting based on TTFT. Default: FALSE (disabled, backward compatible)';
    END IF;
END $$;

-- ============================================================================
-- Sample Policies with Cost Limits
-- ============================================================================

-- Policy 1: Cost-aware engineering policy with PEAK detection
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    use_daily_cost_limit,
    daily_cost_limit,
    use_monthly_cost_limit,
    monthly_cost_limit,
    over_limit_action,
    cost_over_limit_action,
    rpm_limit,
    -- PEAK policy
    enable_peak_detection,
    peak_time_start,
    peak_time_end,
    ttft_percentile,
    ttft_enter_sec,
    ttft_exit_sec,
    daily_token_cap,
    peak_rpm_limit,
    min_ttft_samples
)
VALUES (
    'cost_aware_engineering',
    TRUE,
    10000000,      -- 10M tokens/day hard limit
    TRUE,
    50.0000,       -- $50/day cost limit
    TRUE,
    1000.0000,     -- $1000/month cost limit
    'RPM_THROTTLE',
    'FALLBACK_FREE',  -- Switch to free models when cost limit hit
    12,            -- Normal RPM limit
    -- PEAK policy (enabled)
    TRUE,          -- enable_peak_detection
    '09:00',       -- Peak evaluation starts at 9 AM KST
    '18:00',       -- Peak evaluation ends at 6 PM KST
    75,            -- p75 TTFT
    5.0,           -- Enter PEAK if p75 >= 5.0s
    2.0,           -- Exit PEAK if p75 <= 2.0s
    5000000,       -- PEAK candidate if used >= 5M tokens/day
    25,            -- PEAK RPM limit: 25 requests/min
    10             -- Minimum 10 TTFT samples
)
ON CONFLICT (policy_name) DO UPDATE SET
    daily_cost_limit = EXCLUDED.daily_cost_limit,
    monthly_cost_limit = EXCLUDED.monthly_cost_limit,
    use_daily_cost_limit = EXCLUDED.use_daily_cost_limit,
    use_monthly_cost_limit = EXCLUDED.use_monthly_cost_limit,
    cost_over_limit_action = EXCLUDED.cost_over_limit_action,
    enable_peak_detection = EXCLUDED.enable_peak_detection,
    peak_time_start = EXCLUDED.peak_time_start,
    peak_time_end = EXCLUDED.peak_time_end,
    ttft_percentile = EXCLUDED.ttft_percentile,
    ttft_enter_sec = EXCLUDED.ttft_enter_sec,
    ttft_exit_sec = EXCLUDED.ttft_exit_sec,
    daily_token_cap = EXCLUDED.daily_token_cap,
    peak_rpm_limit = EXCLUDED.peak_rpm_limit,
    min_ttft_samples = EXCLUDED.min_ttft_samples;

-- Policy 2: Strict cost control (BLOCK on cost limit, PEAK disabled)
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    use_daily_cost_limit,
    daily_cost_limit,
    use_monthly_cost_limit,
    monthly_cost_limit,
    over_limit_action,
    cost_over_limit_action,
    rpm_limit,
    enable_peak_detection
)
VALUES (
    'strict_cost_control',
    TRUE,
    5000000,       -- 5M tokens/day
    TRUE,
    20.0000,       -- $20/day cost limit
    TRUE,
    500.0000,      -- $500/month cost limit
    'BLOCK',
    'BLOCK',       -- Hard block on cost limit
    10,
    FALSE          -- PEAK disabled (static limits only)
)
ON CONFLICT (policy_name) DO UPDATE SET
    daily_cost_limit = EXCLUDED.daily_cost_limit,
    monthly_cost_limit = EXCLUDED.monthly_cost_limit,
    use_daily_cost_limit = EXCLUDED.use_daily_cost_limit,
    use_monthly_cost_limit = EXCLUDED.use_monthly_cost_limit,
    cost_over_limit_action = EXCLUDED.cost_over_limit_action,
    enable_peak_detection = EXCLUDED.enable_peak_detection;

-- Policy 3: Cost tracking only (monitoring, no enforcement)
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    use_daily_cost_limit,
    daily_cost_limit,
    use_monthly_cost_limit,
    monthly_cost_limit,
    over_limit_action,
    cost_over_limit_action,
    rpm_limit
)
VALUES (
    'cost_monitoring_only',
    TRUE,
    20000000,      -- 20M tokens/day
    FALSE,         -- Cost tracking enabled but no enforcement
    100.0000,      -- $100/day (for reference only)
    FALSE,
    2000.0000,     -- $2000/month (for reference only)
    'FALLBACK',
    'INHERIT_TOKEN',
    15
)
ON CONFLICT (policy_name) DO NOTHING;

-- ============================================================================
-- Update Views to Include Cost Fields
-- ============================================================================

DROP VIEW IF EXISTS group_policies CASCADE;

CREATE OR REPLACE VIEW group_policies AS
SELECT
    g.id as group_id,
    g.group_name,
    g.parent_group_id,
    pg.group_name as parent_group_name,
    g.depth_level,
    g.description,
    g.is_active,
    g.allowed_models,
    g.allowed_routes,
    p.policy_name,
    -- Token limits
    p.daily_token_limit,
    p.monthly_token_limit,
    -- Cost limits
    p.daily_cost_limit,
    p.monthly_cost_limit,
    p.use_daily_cost_limit,
    p.use_monthly_cost_limit,
    -- Actions
    p.over_limit_action,
    p.cost_over_limit_action,
    p.fallback_model,
    p.rpm_limit,
    p.auto_apply_to_members,
    -- Model transformation (Migration 004)
    p.model_token_limits,
    p.transformation_chain,
    p.model_limit_period,
    p.enable_model_transformation,
    -- PEAK policy (Migration 005)
    p.enable_peak_detection,
    p.peak_time_start,
    p.peak_time_end,
    p.ttft_percentile,
    p.ttft_enter_sec,
    p.ttft_exit_sec,
    p.daily_token_cap,
    p.peak_rpm_limit,
    p.min_ttft_samples,
    COUNT(DISTINCT u.id) as member_count
FROM groups g
LEFT JOIN groups pg ON g.parent_group_id = pg.id
LEFT JOIN usage_policies p ON g.policy_id = p.id
LEFT JOIN users u ON u.group_id = g.id
GROUP BY
    g.id, g.group_name, g.parent_group_id, pg.group_name, g.depth_level,
    g.description, g.is_active, g.allowed_models, g.allowed_routes,
    p.policy_name, p.daily_token_limit, p.monthly_token_limit,
    p.daily_cost_limit, p.monthly_cost_limit,
    p.use_daily_cost_limit, p.use_monthly_cost_limit,
    p.over_limit_action, p.cost_over_limit_action, p.fallback_model,
    p.rpm_limit, p.auto_apply_to_members,
    p.model_token_limits, p.transformation_chain, p.model_limit_period,
    p.enable_model_transformation,
    p.enable_peak_detection, p.peak_time_start, p.peak_time_end,
    p.ttft_percentile, p.ttft_enter_sec, p.ttft_exit_sec,
    p.daily_token_cap, p.peak_rpm_limit, p.min_ttft_samples
ORDER BY g.depth_level, g.group_name;

COMMENT ON VIEW group_policies IS
    'Hierarchical group policies with cost limits (Migration 005).
    Shows cost tracking settings alongside token limits.';

-- ============================================================================
-- Helper Function: Calculate Cost from Tokens (for analytics)
-- ============================================================================

CREATE OR REPLACE FUNCTION calculate_cost_estimate(
    model_name VARCHAR(50),
    prompt_tokens INT,
    completion_tokens INT
)
RETURNS DECIMAL(10,6) AS $$
DECLARE
    input_cost DECIMAL(10,8);
    output_cost DECIMAL(10,8);
    total_cost DECIMAL(10,6);
BEGIN
    -- Model pricing (sync with config.yaml)
    -- Returns cost in USD
    CASE model_name
        -- Anthropic Claude
        WHEN 'claude-3-5-sonnet-20241022' THEN
            input_cost := 0.000003;   -- $3 per 1M tokens
            output_cost := 0.000015;  -- $15 per 1M tokens
        WHEN 'claude-3-5-haiku-20241022' THEN
            input_cost := 0.0000008;  -- $0.80 per 1M tokens
            output_cost := 0.000004;  -- $4 per 1M tokens
        WHEN 'claude-3-haiku-20240307' THEN
            input_cost := 0.00000025; -- $0.25 per 1M tokens
            output_cost := 0.00000125;-- $1.25 per 1M tokens
        WHEN 'claude-3-opus-20240229' THEN
            input_cost := 0.000015;   -- $15 per 1M tokens
            output_cost := 0.000075;  -- $75 per 1M tokens
        WHEN 'claude-3-sonnet-20240229' THEN
            input_cost := 0.000003;
            output_cost := 0.000015;

        -- Free models (internal)
        WHEN 'llama3.1-8b', 'llama3.1-70b', 'mistral-7b' THEN
            input_cost := 0.0;
            output_cost := 0.0;

        -- Default: return 0 for unknown models
        ELSE
            input_cost := 0.0;
            output_cost := 0.0;
    END CASE;

    total_cost := (prompt_tokens * input_cost) + (completion_tokens * output_cost);

    RETURN total_cost;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

COMMENT ON FUNCTION calculate_cost_estimate IS
    'Estimate cost in USD based on model and token counts.
    Used for analytics and historical cost calculation.
    Returns 0.0 for free models (llama, mistral) and unknown models.';

-- ============================================================================
-- Summary
-- ============================================================================
-- Migration 005 adds two major features:
--
-- A. COST-BASED RATE LIMITING (5 columns)
-- 1. ✅ daily_cost_limit (DECIMAL) - Daily cost limit in USD
-- 2. ✅ monthly_cost_limit (DECIMAL) - Monthly cost limit in USD
-- 3. ✅ use_daily_cost_limit (BOOLEAN) - Enable daily cost enforcement
-- 4. ✅ use_monthly_cost_limit (BOOLEAN) - Enable monthly cost enforcement
-- 5. ✅ cost_over_limit_action (VARCHAR) - Action on cost limit exceeded
--
-- B. PEAK/NORMAL DYNAMIC POLICY (9 columns)
-- 6. ✅ peak_time_start (VARCHAR) - PEAK evaluation start time (HH:MM)
-- 7. ✅ peak_time_end (VARCHAR) - PEAK evaluation end time (HH:MM)
-- 8. ✅ ttft_percentile (INT) - TTFT percentile for PEAK detection (0-100)
-- 9. ✅ ttft_enter_sec (FLOAT) - PEAK entry threshold in seconds
-- 10. ✅ ttft_exit_sec (FLOAT) - PEAK exit threshold in seconds (hysteresis)
-- 11. ✅ daily_token_cap (BIGINT) - Daily token threshold for PEAK candidacy
-- 12. ✅ peak_rpm_limit (INT) - RPM limit when in PEAK state
-- 13. ✅ min_ttft_samples (INT) - Minimum TTFT samples for evaluation
-- 14. ✅ enable_peak_detection (BOOLEAN) - Enable PEAK/NORMAL policy
--
-- C. INFRASTRUCTURE
-- 15. ✅ Updated group_policies view with all new fields
-- 16. ✅ calculate_cost_estimate() function for analytics
-- 17. ✅ Sample policies demonstrating cost + PEAK strategies
-- 18. ✅ CHECK constraint for TTFT hysteresis (exit < enter)
--
-- Backward Compatibility:
-- - All new columns default to NULL or FALSE
-- - Existing policies continue to work without cost/PEAK tracking
-- - cost_over_limit_action defaults to 'INHERIT_TOKEN'
-- - enable_peak_detection defaults to FALSE (static limits only)
--
-- Redis Keys (implemented in code):
-- Cost Tracking:
-- - cost:daily:{user_id}:{YYYYMMDD} → FLOAT (USD)  TTL: 2 days
-- - cost:monthly:{user_id}:{YYYYMM} → FLOAT (USD)  TTL: 32 days
--
-- PEAK/NORMAL State:
-- - ttft:global:{minute} → SORTED SET (TTFT measurements)
-- - peak_state:{uid} → "PEAK" or None
-- - peak_reason:{uid} → JSON (entry reason: 4-AND condition)
-- - peak_users → SET (current PEAK users)
-- - last_eval:{uid} → "1" (60s evaluation guard)
-- - low_sample_streak:{uid} → INT (fallback exit counter)
--
-- Next Steps:
-- 1. ✅ Update redis_manager.py with cost + TTFT tracking methods
-- 2. ✅ Update database.py to load cost + PEAK fields in policies
-- 3. ✅ Update custom_callback.py:
--    - Cost calculation and enforcement
--    - TTFT measurement (post_call)
--    - PEAK state check (pre_call)
--    - PEAK evaluation (post_call async)
-- ============================================================================
