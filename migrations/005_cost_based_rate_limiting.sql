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
END $$;

-- ============================================================================
-- Sample Policies with Cost Limits
-- ============================================================================

-- Policy 1: Cost-aware engineering policy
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
    'cost_aware_engineering',
    TRUE,
    10000000,      -- 10M tokens/day
    TRUE,
    50.0000,       -- $50/day cost limit
    TRUE,
    1000.0000,     -- $1000/month cost limit
    'RPM_THROTTLE',
    'FALLBACK_FREE',  -- Switch to free models when cost limit hit
    12
)
ON CONFLICT (policy_name) DO UPDATE SET
    daily_cost_limit = EXCLUDED.daily_cost_limit,
    monthly_cost_limit = EXCLUDED.monthly_cost_limit,
    use_daily_cost_limit = EXCLUDED.use_daily_cost_limit,
    use_monthly_cost_limit = EXCLUDED.use_monthly_cost_limit,
    cost_over_limit_action = EXCLUDED.cost_over_limit_action;

-- Policy 2: Strict cost control (BLOCK on cost limit)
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
    'strict_cost_control',
    TRUE,
    5000000,       -- 5M tokens/day
    TRUE,
    20.0000,       -- $20/day cost limit
    TRUE,
    500.0000,      -- $500/month cost limit
    'BLOCK',
    'BLOCK',       -- Hard block on cost limit
    10
)
ON CONFLICT (policy_name) DO UPDATE SET
    daily_cost_limit = EXCLUDED.daily_cost_limit,
    monthly_cost_limit = EXCLUDED.monthly_cost_limit,
    use_daily_cost_limit = EXCLUDED.use_daily_cost_limit,
    use_monthly_cost_limit = EXCLUDED.use_monthly_cost_limit,
    cost_over_limit_action = EXCLUDED.cost_over_limit_action;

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
    -- Cost limits (NEW)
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
    p.enable_model_transformation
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
-- Migration 005 adds:
--
-- 1. ✅ daily_cost_limit (DECIMAL) - Daily cost limit in USD
-- 2. ✅ monthly_cost_limit (DECIMAL) - Monthly cost limit in USD
-- 3. ✅ use_daily_cost_limit (BOOLEAN) - Enable daily cost enforcement
-- 4. ✅ use_monthly_cost_limit (BOOLEAN) - Enable monthly cost enforcement
-- 5. ✅ cost_over_limit_action (VARCHAR) - Action on cost limit exceeded
-- 6. ✅ Updated group_policies view with cost fields
-- 7. ✅ calculate_cost_estimate() function for analytics
-- 8. ✅ Sample policies demonstrating different cost strategies
--
-- Backward Compatibility:
-- - All new columns default to NULL or FALSE
-- - Existing policies continue to work without cost tracking
-- - cost_over_limit_action defaults to 'INHERIT_TOKEN' (uses token behavior)
--
-- Redis Keys (implemented in code):
-- - cost:daily:{user_id}:{YYYYMMDD} → FLOAT (USD)  TTL: 2 days
-- - cost:monthly:{user_id}:{YYYYMM} → FLOAT (USD)  TTL: 32 days
--
-- Next Steps:
-- 1. Update redis_manager.py with cost tracking methods
-- 2. Update database.py to load cost fields in policies
-- 3. Update custom_callback.py with cost calculation and enforcement
-- ============================================================================
