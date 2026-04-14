-- Migration 004: Model Transformation Policy
--
-- Adds model-based token limits with automatic model transformation
--
-- Features:
-- 1. Per-model token limits (daily/weekly/monthly)
-- 2. Transformation chain (explicit fallback order)
-- 3. Selective activation (enable/disable per policy)
-- 4. Single period selection (daily OR weekly OR monthly)

-- ============================================================================
-- Add Model Transformation Columns to usage_policies
-- ============================================================================

DO $$
BEGIN
    -- Model token limits: {"claude-3-5-sonnet": 1000000, "gpt-4": 500000, "claude-3-haiku": null}
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'model_token_limits'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN model_token_limits JSONB DEFAULT '{}'::jsonb;

        COMMENT ON COLUMN usage_policies.model_token_limits IS
            'Model-specific token limits. Format: {"model_name": token_limit}. null or 0 = unlimited. Example: {"claude-3-5-sonnet": 1000000, "gpt-4": 500000, "claude-3-haiku": null}';
    END IF;

    -- Transformation chain: ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'transformation_chain'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN transformation_chain JSONB DEFAULT '[]'::jsonb;

        COMMENT ON COLUMN usage_policies.transformation_chain IS
            'Ordered list of models for automatic transformation when limit exceeded. Example: ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]. Models are tried in order until one is under limit.';
    END IF;

    -- Limit period: daily, weekly (Monday-based), or monthly
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'model_limit_period'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN model_limit_period VARCHAR(20) DEFAULT 'daily'
            CHECK (model_limit_period IN ('daily', 'weekly', 'monthly'));

        COMMENT ON COLUMN usage_policies.model_limit_period IS
            'Period for model token limits. daily = reset at midnight, weekly = reset Monday 00:00, monthly = reset 1st 00:00';
    END IF;

    -- Enable/disable transformation
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'enable_model_transformation'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN enable_model_transformation BOOLEAN DEFAULT FALSE;

        COMMENT ON COLUMN usage_policies.enable_model_transformation IS
            'Enable automatic model transformation when limits exceeded. If false, requests are blocked instead of transformed.';
    END IF;
END $$;

-- ============================================================================
-- Sample Policies with Model Transformation
-- ============================================================================

-- Policy 1: Engineering - Daily limits with transformation
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    over_limit_action,
    rpm_limit,
    model_token_limits,
    transformation_chain,
    model_limit_period,
    enable_model_transformation
)
VALUES (
    'engineering_with_model_limits',
    TRUE,
    10000000,  -- Overall daily limit: 10M tokens
    'RPM_THROTTLE',
    12,
    '{"claude-3-5-sonnet": 5000000, "gpt-4": 3000000, "claude-3-haiku": null}'::jsonb,
    '["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]'::jsonb,
    'daily',
    TRUE
)
ON CONFLICT (policy_name) DO UPDATE SET
    model_token_limits = EXCLUDED.model_token_limits,
    transformation_chain = EXCLUDED.transformation_chain,
    model_limit_period = EXCLUDED.model_limit_period,
    enable_model_transformation = EXCLUDED.enable_model_transformation;

-- Policy 2: Data Science - Weekly limits (Monday reset)
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    over_limit_action,
    rpm_limit,
    model_token_limits,
    transformation_chain,
    model_limit_period,
    enable_model_transformation
)
VALUES (
    'data_science_weekly',
    FALSE,
    0,  -- No overall daily limit
    'FALLBACK',
    20,
    '{"claude-3-5-sonnet": 30000000, "claude-3-opus": 10000000, "llama-3-70b": null}'::jsonb,
    '["claude-3-opus", "claude-3-5-sonnet", "llama-3-70b"]'::jsonb,
    'weekly',
    TRUE
)
ON CONFLICT (policy_name) DO UPDATE SET
    model_token_limits = EXCLUDED.model_token_limits,
    transformation_chain = EXCLUDED.transformation_chain,
    model_limit_period = EXCLUDED.model_limit_period,
    enable_model_transformation = EXCLUDED.enable_model_transformation;

-- Policy 3: Customer Success - Monthly limits
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    over_limit_action,
    rpm_limit,
    model_token_limits,
    transformation_chain,
    model_limit_period,
    enable_model_transformation
)
VALUES (
    'customer_success_monthly',
    TRUE,
    1000000,  -- Daily limit: 1M tokens
    'BLOCK',
    10,
    '{"claude-3-5-sonnet": 50000000, "claude-3-haiku": null}'::jsonb,
    '["claude-3-5-sonnet", "claude-3-haiku"]'::jsonb,
    'monthly',
    TRUE
)
ON CONFLICT (policy_name) DO UPDATE SET
    model_token_limits = EXCLUDED.model_token_limits,
    transformation_chain = EXCLUDED.transformation_chain,
    model_limit_period = EXCLUDED.model_limit_period,
    enable_model_transformation = EXCLUDED.enable_model_transformation;

-- Policy 4: Disabled transformation (backward compatibility)
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    over_limit_action,
    rpm_limit,
    model_token_limits,
    transformation_chain,
    model_limit_period,
    enable_model_transformation
)
VALUES (
    'simple_policy_no_transformation',
    TRUE,
    5000000,
    'BLOCK',
    15,
    '{}'::jsonb,  -- Empty = no model limits
    '[]'::jsonb,  -- Empty = no transformation
    'daily',
    FALSE  -- Disabled
)
ON CONFLICT (policy_name) DO NOTHING;

-- ============================================================================
-- Helper Function: Get Period Key for Redis
-- ============================================================================

CREATE OR REPLACE FUNCTION get_model_usage_period_key(
    period_type VARCHAR(20),
    at_time TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
RETURNS TEXT AS $$
DECLARE
    year INT;
    month INT;
    day INT;
    week_num INT;
BEGIN
    year := EXTRACT(YEAR FROM at_time);
    month := EXTRACT(MONTH FROM at_time);
    day := EXTRACT(DAY FROM at_time);

    CASE period_type
        WHEN 'daily' THEN
            -- Format: YYYYMMDD
            RETURN year || LPAD(month::TEXT, 2, '0') || LPAD(day::TEXT, 2, '0');

        WHEN 'weekly' THEN
            -- Format: YYYYWNN (ISO week number, Monday-based)
            week_num := EXTRACT(WEEK FROM at_time);
            RETURN year || 'W' || LPAD(week_num::TEXT, 2, '0');

        WHEN 'monthly' THEN
            -- Format: YYYYMM
            RETURN year || LPAD(month::TEXT, 2, '0');

        ELSE
            RAISE EXCEPTION 'Invalid period_type: %. Must be daily, weekly, or monthly', period_type;
    END CASE;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

COMMENT ON FUNCTION get_model_usage_period_key IS
    'Generate Redis key suffix for model usage tracking based on period type. Examples: daily=20260414, weekly=2026W15, monthly=202604';

-- ============================================================================
-- Validation Function: Check Transformation Chain
-- ============================================================================

CREATE OR REPLACE FUNCTION validate_transformation_chain(
    chain JSONB,
    model_limits JSONB
)
RETURNS BOOLEAN AS $$
DECLARE
    model TEXT;
    has_unlimited BOOLEAN := FALSE;
BEGIN
    -- Empty chain is valid (no transformation)
    IF jsonb_array_length(chain) = 0 THEN
        RETURN TRUE;
    END IF;

    -- Check each model in chain
    FOR i IN 0..jsonb_array_length(chain)-1 LOOP
        model := chain->>i;

        -- Check if model has limit defined
        IF NOT (model_limits ? model) THEN
            RAISE WARNING 'Model % in transformation_chain not found in model_token_limits', model;
        END IF;

        -- Check if model is unlimited (null or 0)
        IF (model_limits->>model) IS NULL OR (model_limits->>model)::BIGINT = 0 THEN
            has_unlimited := TRUE;
        END IF;
    END LOOP;

    -- Last model in chain should be unlimited (safety net)
    IF NOT has_unlimited THEN
        RAISE WARNING 'Transformation chain should have at least one unlimited model at the end';
    END IF;

    RETURN TRUE;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION validate_transformation_chain IS
    'Validate transformation chain: checks if models exist in limits and recommends having unlimited model at end';

-- ============================================================================
-- Update Views to Show Model Transformation Info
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
    p.daily_token_limit,
    p.monthly_token_limit,
    p.over_limit_action,
    p.fallback_model,
    p.rpm_limit,
    p.auto_apply_to_members,
    -- NEW: Model transformation fields
    p.model_token_limits,
    p.transformation_chain,
    p.model_limit_period,
    p.enable_model_transformation,
    COUNT(DISTINCT u.id) as member_count
FROM groups g
LEFT JOIN groups pg ON g.parent_group_id = pg.id
LEFT JOIN usage_policies p ON g.policy_id = p.id
LEFT JOIN users u ON u.group_id = g.id
GROUP BY g.id, g.group_name, g.parent_group_id, pg.group_name, g.depth_level,
         g.description, g.is_active, g.allowed_models, g.allowed_routes,
         p.policy_name, p.daily_token_limit, p.monthly_token_limit,
         p.over_limit_action, p.fallback_model, p.rpm_limit, p.auto_apply_to_members,
         p.model_token_limits, p.transformation_chain, p.model_limit_period,
         p.enable_model_transformation
ORDER BY g.depth_level, g.group_name;

-- ============================================================================
-- Summary
-- ============================================================================
-- This migration adds:
--
-- 1. ✅ model_token_limits (JSONB) - Per-model token limits
-- 2. ✅ transformation_chain (JSONB) - Ordered fallback models
-- 3. ✅ model_limit_period (daily/weekly/monthly) - Single selection
-- 4. ✅ enable_model_transformation (BOOLEAN) - Selective activation
-- 5. ✅ get_model_usage_period_key() - Redis key generation
-- 6. ✅ validate_transformation_chain() - Chain validation
-- 7. ✅ Sample policies with different configurations
-- 8. ✅ Updated group_policies view
--
-- Redis Key Format:
-- - Daily:   model_tokens:{user_id}:20260414 → HASH {model: tokens}
-- - Weekly:  model_tokens:{user_id}:2026W15 → HASH {model: tokens}
-- - Monthly: model_tokens:{user_id}:202604 → HASH {model: tokens}
--
-- Example Flow:
-- 1. User requests claude-3-5-sonnet
-- 2. Check: model_tokens:user123:20260414["claude-3-5-sonnet"] < 5000000?
-- 3. If YES → Use claude-3-5-sonnet
-- 4. If NO → Try next in chain: gpt-4
-- 5. If gpt-4 also exceeded → Try claude-3-haiku (unlimited)
-- ============================================================================
