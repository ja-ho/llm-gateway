-- LLM Gateway Database Schema - Migration 003+004+005+006 Integrated
-- PostgreSQL 12+

SELECT 'CREATE DATABASE litellm_db'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'litellm_db')\gexec

-- ============================================================================
-- USAGE POLICIES (Migration 003+004+005+006)
-- ============================================================================
CREATE TABLE IF NOT EXISTS usage_policies (
    id SERIAL PRIMARY KEY,
    policy_name VARCHAR(50) NOT NULL UNIQUE,
    description TEXT,

    -- Base token limits
    use_daily_limit BOOLEAN DEFAULT FALSE,
    use_monthly_limit BOOLEAN DEFAULT FALSE,
    daily_token_limit BIGINT,
    monthly_token_limit BIGINT,
    over_limit_action VARCHAR(20) DEFAULT 'BLOCK' CHECK (over_limit_action IN ('BLOCK', 'FALLBACK', 'RPM_THROTTLE')),
    fallback_model VARCHAR(50) DEFAULT 'claude-3-haiku-20240307',

    -- Migration 003: RPM
    rpm_limit INT DEFAULT 12,
    auto_apply_to_members BOOLEAN DEFAULT FALSE,

    -- Migration 004: Model transformation
    model_token_limits JSONB DEFAULT '{}'::jsonb,
    transformation_chain JSONB DEFAULT '[]'::jsonb,
    model_limit_period VARCHAR(20) DEFAULT 'daily' CHECK (model_limit_period IN ('daily', 'weekly', 'monthly')),
    enable_model_transformation BOOLEAN DEFAULT FALSE,

    -- Migration 005: Cost limits
    use_daily_cost_limit BOOLEAN DEFAULT FALSE,
    use_monthly_cost_limit BOOLEAN DEFAULT FALSE,
    daily_cost_limit DECIMAL(10,4) DEFAULT NULL,
    monthly_cost_limit DECIMAL(10,4) DEFAULT NULL,
    cost_over_limit_action VARCHAR(20) DEFAULT 'INHERIT_TOKEN' CHECK (cost_over_limit_action IN ('BLOCK', 'FALLBACK_FREE', 'RPM_THROTTLE', 'INHERIT_TOKEN')),

    -- Migration 006: Budget-based rate limiting
    budget_over_action VARCHAR(30) DEFAULT 'INHERIT_COST' CHECK (budget_over_action IN ('BLOCK', 'BLOCK_WITH_SUGGESTION', 'AUTO_TRANSFORM', 'FALLBACK_FREE', 'RPM_THROTTLE', 'INHERIT_COST')),

    -- Migration 005: PEAK policy
    enable_peak_detection BOOLEAN DEFAULT FALSE,
    peak_time_start VARCHAR(5) DEFAULT '00:00',
    peak_time_end VARCHAR(5) DEFAULT '00:00',
    ttft_percentile INT DEFAULT 75 CHECK (ttft_percentile >= 0 AND ttft_percentile <= 100),
    ttft_enter_sec FLOAT DEFAULT 5.0,
    ttft_exit_sec FLOAT DEFAULT 2.0,
    daily_token_cap BIGINT DEFAULT NULL,
    peak_rpm_limit INT DEFAULT 25,
    min_ttft_samples INT DEFAULT 10,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT ttft_hysteresis CHECK (ttft_exit_sec < ttft_enter_sec)
);

-- ============================================================================
-- GLOBAL CONFIG (Migration 006: Budget thresholds)
-- ============================================================================
CREATE TABLE IF NOT EXISTS global_config (
    config_id SERIAL PRIMARY KEY,
    use_global_daily_limit BOOLEAN DEFAULT TRUE,
    use_global_monthly_limit BOOLEAN DEFAULT TRUE,
    global_daily_limit BIGINT,
    global_monthly_limit BIGINT,
    global_over_limit_action VARCHAR(20) DEFAULT 'BLOCK' CHECK (global_over_limit_action IN ('BLOCK', 'FALLBACK', 'RPM_THROTTLE')),
    global_fallback_model VARCHAR(50) DEFAULT 'claude-3-haiku-20240307',
    system_pause BOOLEAN DEFAULT FALSE,

    -- Migration 006: Budget warning thresholds (applies to ALL teams globally)
    budget_warning_threshold_1 INT DEFAULT 80 CHECK (budget_warning_threshold_1 >= 0 AND budget_warning_threshold_1 <= 100),
    budget_warning_threshold_2 INT DEFAULT 90 CHECK (budget_warning_threshold_2 >= 0 AND budget_warning_threshold_2 <= 100),

    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- LLM MODELS TABLE (Model Configuration Management)
-- ============================================================================
CREATE TABLE IF NOT EXISTS llm_models (
    id SERIAL PRIMARY KEY,
    model_name VARCHAR(100) NOT NULL UNIQUE,
    provider VARCHAR(50) NOT NULL,
    litellm_model VARCHAR(100) NOT NULL,

    -- API configuration
    api_base TEXT,
    api_key_env VARCHAR(50),
    api_key_required BOOLEAN DEFAULT TRUE,

    -- Model specifications
    max_tokens INT NOT NULL DEFAULT 128000,
    max_output_tokens INT DEFAULT 4096,

    -- Cost (per token)
    input_cost_per_token DECIMAL(12,10) DEFAULT 0,
    output_cost_per_token DECIMAL(12,10) DEFAULT 0,

    -- Feature support
    supports_function_calling BOOLEAN DEFAULT FALSE,
    supports_vision BOOLEAN DEFAULT FALSE,
    supports_streaming BOOLEAN DEFAULT TRUE,

    -- Status
    is_active BOOLEAN DEFAULT TRUE,

    -- Metadata
    description TEXT,
    tags JSONB DEFAULT '[]'::jsonb,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_llm_models_provider ON llm_models(provider);
CREATE INDEX IF NOT EXISTS idx_llm_models_is_active ON llm_models(is_active);
CREATE INDEX IF NOT EXISTS idx_llm_models_model_name ON llm_models(model_name);

COMMENT ON TABLE llm_models IS 'LLM model configurations. Source of truth for config.yaml generation via build_config_from_db.py';
COMMENT ON COLUMN llm_models.provider IS 'Provider name: anthropic, openai, deepseek, google, ollama, etc.';
COMMENT ON COLUMN llm_models.is_active IS 'Only active models are included in config.yaml';
COMMENT ON COLUMN llm_models.litellm_model IS 'LiteLLM model identifier (e.g., anthropic/claude-3-5-sonnet-20241022)';

-- TOBE: Future LiteLLM Prisma Integration (after PoC testing)
-- ============================================================================
-- When LiteLLM Prisma DB integration is tested and approved:
--
-- 1. Add sync trigger to automatically populate LiteLLM_ProxyModelTable
-- 2. Enable store_model_in_db: true in config.yaml
-- 3. Models will auto-reload without LiteLLM restart
--
-- Current workflow (manual):
--   1. INSERT/UPDATE llm_models
--   2. Run: python config/build_config_from_db.py
--   3. Restart: docker restart llm-gateway-litellm
--
-- Future workflow (auto):
--   1. INSERT/UPDATE llm_models
--   2. Trigger syncs to LiteLLM_ProxyModelTable
--   3. LiteLLM auto-reloads (no restart needed!)
--
-- See migrations/TOBE_litellm_prisma_sync.sql for implementation plan
-- ============================================================================

-- ============================================================================
-- GROUPS (Migration 003: renamed from teams, hierarchical)
-- Migration 009: UUID → BIGSERIAL for performance
-- ============================================================================
CREATE TABLE IF NOT EXISTS groups (
    id BIGSERIAL PRIMARY KEY,
    group_name VARCHAR(100) NOT NULL,
    description TEXT,
    parent_group_id BIGINT REFERENCES groups(id) ON DELETE RESTRICT,
    depth_level INT DEFAULT 0 CHECK (depth_level >= 0 AND depth_level <= 4),
    policy_id INT REFERENCES usage_policies(id) ON DELETE SET NULL,
    allowed_models JSONB DEFAULT '[]'::jsonb,
    allowed_routes JSONB DEFAULT '[]'::jsonb,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT groups_name_parent_unique UNIQUE (group_name, parent_group_id)
);

-- ============================================================================
-- AGENTS
-- Migration 009: UUID → BIGSERIAL for performance
-- ============================================================================
CREATE TABLE IF NOT EXISTS agents (
    id BIGSERIAL PRIMARY KEY,
    agent_name VARCHAR(100) NOT NULL UNIQUE,
    agent_type VARCHAR(50) NOT NULL CHECK (agent_type IN ('internal_model_agent', 'external_model_agent')),
    description TEXT,
    policy_id INT REFERENCES usage_policies(id) ON DELETE SET NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- USERS (Migration 003: team_id → group_id)
-- Migration 009: UUID → BIGSERIAL for performance
-- ============================================================================
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username VARCHAR(100),
    email VARCHAR(255),
    name VARCHAR(255),
    group_id BIGINT REFERENCES groups(id) ON DELETE SET NULL,
    agent_id BIGINT REFERENCES agents(id) ON DELETE SET NULL,
    role VARCHAR(20) DEFAULT 'user' CHECK (role IN ('user', 'team_admin', 'sys_admin')),
    api_key_hash VARCHAR(255) UNIQUE NOT NULL,
    policy_id INT REFERENCES usage_policies(id) ON DELETE SET NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- TOKEN USAGE LOGS (Migration 003: team_id → group_id, Migration 008: analytics)
-- Migration 009: UUID → BIGINT for performance (4x smaller indexes, faster JOINs)
-- ============================================================================
CREATE TABLE IF NOT EXISTS token_usage_logs (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    group_id BIGINT REFERENCES groups(id) ON DELETE SET NULL,
    agent_id BIGINT REFERENCES agents(id) ON DELETE SET NULL,

    -- Model tracking (Migration 008: new schema only)
    model VARCHAR(100),                     -- Executed model (used by kafka_postgres_worker)
    original_model VARCHAR(100),            -- Original requested model (for fallback tracking)

    -- Token usage
    prompt_tokens INT NOT NULL DEFAULT 0,
    completion_tokens INT NOT NULL DEFAULT 0,
    total_tokens INT NOT NULL DEFAULT 0,

    -- Analytics fields (Migration 008)
    latency_ms INTEGER,                     -- Performance tracking
    group_name VARCHAR(100),                -- Denormalized for fast queries
    agent_name VARCHAR(100),                -- Denormalized for fast queries
    session_id VARCHAR(100),                -- Session-based analytics
    policy_mode VARCHAR(50),                -- BLOCK, FALLBACK, RPM_THROTTLE

    -- Status
    is_redirected BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- INDEXES
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_users_api_key_hash ON users(api_key_hash);
CREATE INDEX IF NOT EXISTS idx_users_group_id ON users(group_id);
CREATE INDEX IF NOT EXISTS idx_users_agent_id ON users(agent_id);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);

CREATE INDEX IF NOT EXISTS idx_groups_is_active ON groups(is_active);
CREATE INDEX IF NOT EXISTS idx_groups_parent_id ON groups(parent_group_id);

CREATE INDEX IF NOT EXISTS idx_agents_agent_name ON agents(agent_name);
CREATE INDEX IF NOT EXISTS idx_agents_agent_type ON agents(agent_type);

-- Token usage logs indexes (base)
CREATE INDEX IF NOT EXISTS idx_logs_user_id ON token_usage_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_logs_group_id ON token_usage_logs(group_id);
CREATE INDEX IF NOT EXISTS idx_logs_agent_id ON token_usage_logs(agent_id);
CREATE INDEX IF NOT EXISTS idx_logs_created_at ON token_usage_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_user_created ON token_usage_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_group_created ON token_usage_logs(group_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_agent_created ON token_usage_logs(agent_id, created_at DESC);

-- Token usage logs indexes (Migration 008: analytics)
CREATE INDEX IF NOT EXISTS idx_logs_session_id ON token_usage_logs(session_id) WHERE session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_logs_policy_mode ON token_usage_logs(policy_mode) WHERE policy_mode IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_logs_model ON token_usage_logs(model);
CREATE INDEX IF NOT EXISTS idx_logs_redirected ON token_usage_logs(is_redirected, original_model) WHERE is_redirected = TRUE;
CREATE INDEX IF NOT EXISTS idx_logs_group_time_model ON token_usage_logs(group_id, created_at DESC, model);

-- ============================================================================
-- TRIGGERS: Circular Reference Prevention
-- Migration 009: UUID → BIGINT
-- ============================================================================
CREATE OR REPLACE FUNCTION prevent_circular_group_reference()
RETURNS TRIGGER AS $$
DECLARE
    current_depth INT := 0;
    temp_parent BIGINT;
BEGIN
    IF NEW.parent_group_id = NEW.id THEN
        RAISE EXCEPTION 'Group cannot be its own parent';
    END IF;

    IF NEW.parent_group_id IS NULL THEN
        NEW.depth_level := 0;
        RETURN NEW;
    END IF;

    temp_parent := NEW.parent_group_id;
    current_depth := 1;

    WHILE temp_parent IS NOT NULL LOOP
        IF temp_parent = NEW.id THEN
            RAISE EXCEPTION 'Circular group reference detected';
        END IF;
        IF current_depth > 4 THEN
            RAISE EXCEPTION 'Maximum group depth (5 levels) exceeded';
        END IF;
        SELECT parent_group_id INTO temp_parent FROM groups WHERE id = temp_parent;
        current_depth := current_depth + 1;
    END LOOP;

    NEW.depth_level := current_depth;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS check_group_circular_reference ON groups;
CREATE TRIGGER check_group_circular_reference
    BEFORE INSERT OR UPDATE OF parent_group_id ON groups
    FOR EACH ROW EXECUTE FUNCTION prevent_circular_group_reference();

-- ============================================================================
-- HELPER FUNCTIONS
-- ============================================================================

-- Get ancestor groups (bottom-up)
CREATE OR REPLACE FUNCTION get_ancestor_groups(group_uuid UUID)
RETURNS TABLE(group_id UUID, group_name VARCHAR, policy_id INT, depth INT) AS $$
BEGIN
    RETURN QUERY
    WITH RECURSIVE ancestors AS (
        SELECT g.id AS group_id, g.group_name, g.policy_id, 0 AS depth
        FROM groups g WHERE g.id = group_uuid
        UNION ALL
        SELECT g.id, g.group_name, g.policy_id, a.depth + 1
        FROM groups g
        INNER JOIN ancestors a ON g.id = a.parent_group_id
        WHERE g.parent_group_id IS NOT NULL
    )
    SELECT * FROM ancestors ORDER BY depth ASC;
END;
$$ LANGUAGE plpgsql;

-- Get descendant groups (top-down)
CREATE OR REPLACE FUNCTION get_descendant_groups(group_uuid UUID)
RETURNS TABLE(group_id UUID, group_name VARCHAR, depth INT) AS $$
BEGIN
    RETURN QUERY
    WITH RECURSIVE descendants AS (
        SELECT g.id AS group_id, g.group_name, 0 AS depth
        FROM groups g WHERE g.id = group_uuid
        UNION ALL
        SELECT g.id, g.group_name, d.depth + 1
        FROM groups g
        INNER JOIN descendants d ON g.parent_group_id = d.group_id
    )
    SELECT * FROM descendants ORDER BY depth ASC;
END;
$$ LANGUAGE plpgsql;

-- Get allowed models union
CREATE OR REPLACE FUNCTION get_allowed_models_union(user_uuid UUID)
RETURNS JSONB AS $$
DECLARE
    user_group_id UUID;
    models_union JSONB := '[]'::jsonb;
BEGIN
    SELECT group_id INTO user_group_id FROM users WHERE id = user_uuid;
    IF user_group_id IS NULL THEN
        RETURN models_union;
    END IF;

    SELECT jsonb_agg(DISTINCT elem) INTO models_union
    FROM (
        SELECT jsonb_array_elements(g.allowed_models) as elem
        FROM get_ancestor_groups(user_group_id) anc
        JOIN groups g ON g.id = anc.group_id
        WHERE g.allowed_models IS NOT NULL AND g.allowed_models != '[]'::jsonb
    ) sub;

    RETURN COALESCE(models_union, '[]'::jsonb);
END;
$$ LANGUAGE plpgsql;

-- Get cumulative group usage
CREATE OR REPLACE FUNCTION get_cumulative_group_usage(
    group_uuid UUID,
    start_time TIMESTAMP WITH TIME ZONE,
    end_time TIMESTAMP WITH TIME ZONE
)
RETURNS BIGINT AS $$
BEGIN
    RETURN COALESCE((
        SELECT SUM(tul.total_tokens)
        FROM token_usage_logs tul
        WHERE tul.group_id IN (SELECT group_id FROM get_descendant_groups(group_uuid))
        AND tul.created_at >= start_time AND tul.created_at < end_time
    ), 0);
END;
$$ LANGUAGE plpgsql;

-- Migration 004: Period key for Redis
CREATE OR REPLACE FUNCTION get_model_usage_period_key(
    period_type VARCHAR(20),
    at_time TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
RETURNS TEXT AS $$
DECLARE
    yr INT := EXTRACT(YEAR FROM at_time);
    mo INT := EXTRACT(MONTH FROM at_time);
    dy INT := EXTRACT(DAY FROM at_time);
    wk INT;
BEGIN
    CASE period_type
        WHEN 'daily' THEN RETURN yr || LPAD(mo::TEXT, 2, '0') || LPAD(dy::TEXT, 2, '0');
        WHEN 'weekly' THEN
            wk := EXTRACT(WEEK FROM at_time);
            RETURN yr || 'W' || LPAD(wk::TEXT, 2, '0');
        WHEN 'monthly' THEN RETURN yr || LPAD(mo::TEXT, 2, '0');
        ELSE RAISE EXCEPTION 'Invalid period_type: %', period_type;
    END CASE;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- Migration 005: Cost estimate
CREATE OR REPLACE FUNCTION calculate_cost_estimate(
    model_name VARCHAR(50),
    prompt_tokens INT,
    completion_tokens INT
)
RETURNS DECIMAL(10,6) AS $$
DECLARE
    input_cost DECIMAL(10,8);
    output_cost DECIMAL(10,8);
BEGIN
    CASE model_name
        WHEN 'claude-3-5-sonnet-20241022' THEN input_cost := 0.000003; output_cost := 0.000015;
        WHEN 'claude-3-5-haiku-20241022' THEN input_cost := 0.0000008; output_cost := 0.000004;
        WHEN 'claude-3-haiku-20240307' THEN input_cost := 0.00000025; output_cost := 0.00000125;
        WHEN 'claude-3-opus-20240229' THEN input_cost := 0.000015; output_cost := 0.000075;
        WHEN 'llama3.1-8b', 'llama3.1-70b', 'mistral-7b' THEN input_cost := 0.0; output_cost := 0.0;
        ELSE input_cost := 0.0; output_cost := 0.0;
    END CASE;
    RETURN (prompt_tokens * input_cost) + (completion_tokens * output_cost);
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ============================================================================
-- SAMPLE DATA
-- ============================================================================

INSERT INTO global_config (config_id, use_global_daily_limit, use_global_monthly_limit,
    global_daily_limit, global_monthly_limit, global_over_limit_action, system_pause)
VALUES (1, TRUE, TRUE, 10000000, 300000000, 'BLOCK', FALSE)
ON CONFLICT (config_id) DO NOTHING;

INSERT INTO usage_policies (policy_name, use_daily_limit, daily_token_limit, use_monthly_limit, monthly_token_limit,
    over_limit_action, fallback_model, rpm_limit, enable_model_transformation, enable_peak_detection)
VALUES
    ('engineering_team_policy', TRUE, 10000000, TRUE, 300000000, 'RPM_THROTTLE', 'claude-3-5-haiku-20241022', 12, TRUE, TRUE),
    ('data_science_team_policy', FALSE, 0, TRUE, 500000000, 'FALLBACK', 'llama-3-8b', 20, TRUE, FALSE),
    ('customer_success_policy', TRUE, 2000000, TRUE, 60000000, 'BLOCK', NULL, 10, FALSE, FALSE),
    ('free_tier', TRUE, 50000, TRUE, 1000000, 'BLOCK', 'claude-3-haiku-20240307', 12, FALSE, FALSE),
    ('standard_tier', TRUE, 200000, TRUE, 5000000, 'FALLBACK', 'claude-3-haiku-20240307', 12, FALSE, FALSE),
    ('premium_tier', TRUE, 1000000, TRUE, 30000000, 'FALLBACK', 'claude-3-5-haiku-20241022', 15, FALSE, FALSE),
    ('unlimited', FALSE, NULL, FALSE, NULL, 'BLOCK', NULL, 30, FALSE, FALSE)
ON CONFLICT (policy_name) DO NOTHING;

-- Migration 006: Budget-aware policy with progressive model transformation
INSERT INTO usage_policies (
    policy_name, description,
    use_daily_limit, daily_token_limit,
    use_monthly_limit, monthly_token_limit,
    use_daily_cost_limit, daily_cost_limit,
    use_monthly_cost_limit, monthly_cost_limit,
    cost_over_limit_action, budget_over_action,
    transformation_chain,
    enable_model_transformation,
    over_limit_action, rpm_limit
) VALUES (
    'cost_aware_engineering',
    'Budget-aware policy with progressive model transformation based on budget usage',
    TRUE, 1000000,
    TRUE, 30000000,
    TRUE, 50.0,
    TRUE, 1000.0,
    'FALLBACK_FREE', 'AUTO_TRANSFORM',
    '[
        {"model": "claude-opus-4", "budget_threshold_pct": 50},
        {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
        {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
        {"model": "llama3.1-70b"}
    ]'::jsonb,
    TRUE,
    'FALLBACK', 12
) ON CONFLICT (policy_name) DO NOTHING;

INSERT INTO llm_models (
    model_name, provider, litellm_model,
    api_key_env, api_key_required,
    max_tokens, max_output_tokens,
    input_cost_per_token, output_cost_per_token,
    supports_function_calling, supports_vision,
    is_active, description
) VALUES
    -- Anthropic Claude models
    ('claude-3-5-sonnet-20241022', 'anthropic', 'anthropic/claude-3-5-sonnet-20241022',
     'ANTHROPIC_API_KEY', TRUE, 200000, 8192,
     0.000003, 0.000015, TRUE, TRUE, TRUE,
     'Most intelligent Claude model. Best for complex reasoning and coding.'),

    ('claude-3-5-haiku-20241022', 'anthropic', 'anthropic/claude-3-5-haiku-20241022',
     'ANTHROPIC_API_KEY', TRUE, 200000, 8192,
     0.0000008, 0.000004, TRUE, FALSE, TRUE,
     'Fastest Claude model. Best for simple tasks and high-throughput scenarios.'),

    ('claude-3-opus-20240229', 'anthropic', 'anthropic/claude-3-opus-20240229',
     'ANTHROPIC_API_KEY', TRUE, 200000, 4096,
     0.000015, 0.000075, TRUE, TRUE, FALSE,
     'Previous flagship model (deprecated, use Sonnet 3.5 instead)'),

    ('claude-3-haiku-20240307', 'anthropic', 'anthropic/claude-3-haiku-20240307',
     'ANTHROPIC_API_KEY', TRUE, 200000, 4096,
     0.00000025, 0.00000125, FALSE, FALSE, TRUE,
     'Legacy fast model (use Haiku 3.5 for better performance)'),

    -- OpenAI GPT models
    ('gpt-4o', 'openai', 'openai/gpt-4o',
     'OPENAI_API_KEY', TRUE, 128000, 16384,
     0.0000025, 0.00001, TRUE, TRUE, TRUE,
     'GPT-4o multimodal flagship model'),

    ('gpt-4o-mini', 'openai', 'openai/gpt-4o-mini',
     'OPENAI_API_KEY', TRUE, 128000, 16384,
     0.00000015, 0.0000006, TRUE, TRUE, TRUE,
     'Affordable and intelligent small model'),

    ('gpt-4-turbo', 'openai', 'openai/gpt-4-turbo',
     'OPENAI_API_KEY', TRUE, 128000, 4096,
     0.00001, 0.00003, TRUE, TRUE, FALSE,
     'Previous GPT-4 Turbo (use gpt-4o instead)'),

    -- DeepSeek models
    ('deepseek-chat', 'deepseek', 'deepseek/deepseek-chat',
     'DEEPSEEK_API_KEY', TRUE, 64000, 8192,
     0.00000014, 0.00000028, TRUE, FALSE, TRUE,
     'DeepSeek V3 - Cost-effective reasoning model'),

    ('deepseek-coder', 'deepseek', 'deepseek/deepseek-coder',
     'DEEPSEEK_API_KEY', TRUE, 64000, 8192,
     0.00000014, 0.00000028, TRUE, FALSE, TRUE,
     'DeepSeek specialized coding model'),

    -- Ollama (Local - Free)
    ('llama3.1-8b', 'ollama', 'ollama/llama3.1:8b',
     NULL, FALSE, 128000, 8192,
     0, 0, TRUE, FALSE, TRUE,
     'Local Llama 3.1 8B model (free, runs locally via Ollama)'),

    ('llama3.1-70b', 'ollama', 'ollama/llama3.1:70b',
     NULL, FALSE, 128000, 8192,
     0, 0, TRUE, FALSE, FALSE,
     'Local Llama 3.1 70B model (requires GPU, disabled by default)'),

    ('mistral-7b', 'ollama', 'ollama/mistral:7b',
     NULL, FALSE, 32000, 8192,
     0, 0, FALSE, FALSE, TRUE,
     'Local Mistral 7B model (lightweight, good for testing)')

ON CONFLICT (model_name) DO NOTHING;

INSERT INTO groups (id, group_name, description, parent_group_id, depth_level, policy_id, allowed_models, allowed_routes, is_active)
VALUES
    ('11111111-e89b-12d3-a456-426614174000'::UUID, 'Engineering', 'Engineering department', NULL, 0,
     (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy'), '[]'::jsonb, '[]'::jsonb, TRUE),
    ('22222222-e89b-12d3-a456-426614174000'::UUID, 'Data Science', 'Data science department', NULL, 0,
     (SELECT id FROM usage_policies WHERE policy_name = 'data_science_team_policy'),
     '["claude-3-5-sonnet-20241022", "claude-3-opus-20240229"]'::jsonb, '[]'::jsonb, TRUE),
    ('33333333-e89b-12d3-a456-426614174000'::UUID, 'Customer Success', 'Customer success', NULL, 0,
     (SELECT id FROM usage_policies WHERE policy_name = 'customer_success_policy'),
     '["claude-3-5-haiku-20241022"]'::jsonb, '[]'::jsonb, TRUE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO agents (id, agent_name, agent_type, description, policy_id, is_active)
VALUES
    ('a1111111-e89b-12d3-a456-426614174000'::UUID, 'customer-support-chatbot', 'external_model_agent',
     'Customer chatbot', (SELECT id FROM usage_policies WHERE policy_name = 'customer_success_policy'), TRUE),
    ('a2222222-e89b-12d3-a456-426614174000'::UUID, 'slack-bot', 'internal_model_agent',
     'Internal Slack bot', (SELECT id FROM usage_policies WHERE policy_name = 'standard_tier'), TRUE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO users (id, username, email, name, group_id, role, api_key_hash, is_active)
VALUES
    ('00000000-0000-0000-0000-000000000001'::UUID, 'admin', 'admin@company.com', 'System Admin',
     NULL, 'sys_admin', 'admin_key_' || md5(random()::text), TRUE),
    ('00000000-0000-0000-0000-000000000002'::UUID, 'eng_admin', 'eng-admin@company.com', 'Eng Lead',
     '11111111-e89b-12d3-a456-426614174000'::UUID, 'team_admin', 'eng_admin_' || md5(random()::text), TRUE),
    ('00000000-0000-0000-0000-000000000003'::UUID, 'ds_admin', 'ds-admin@company.com', 'DS Lead',
     '22222222-e89b-12d3-a456-426614174000'::UUID, 'team_admin', 'ds_admin_' || md5(random()::text), TRUE)
ON CONFLICT (id) DO NOTHING;

-- ============================================================================
-- AUTO-UPDATE TRIGGERS
-- ============================================================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS update_usage_policies_updated_at ON usage_policies;
CREATE TRIGGER update_usage_policies_updated_at BEFORE UPDATE ON usage_policies
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_global_config_updated_at ON global_config;
CREATE TRIGGER update_global_config_updated_at BEFORE UPDATE ON global_config
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_groups_updated_at ON groups;
CREATE TRIGGER update_groups_updated_at BEFORE UPDATE ON groups
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_agents_updated_at ON agents;
CREATE TRIGGER update_agents_updated_at BEFORE UPDATE ON agents
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_users_updated_at ON users;
CREATE TRIGGER update_users_updated_at BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_llm_models_updated_at ON llm_models;
CREATE TRIGGER update_llm_models_updated_at BEFORE UPDATE ON llm_models
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- LLM MODELS CHANGE NOTIFICATION (for auto config.yaml rebuild)
-- ============================================================================

-- Function: Notify when llm_models table changes
CREATE OR REPLACE FUNCTION notify_llm_models_change()
RETURNS TRIGGER AS $$
BEGIN
    -- Send notification to listeners
    PERFORM pg_notify(
        'llm_models_changed',
        json_build_object(
            'operation', TG_OP,
            'model_name', COALESCE(NEW.model_name, OLD.model_name),
            'is_active', COALESCE(NEW.is_active, OLD.is_active),
            'timestamp', CURRENT_TIMESTAMP
        )::text
    );

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    ELSE
        RETURN NEW;
    END IF;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION notify_llm_models_change IS
    'Sends PostgreSQL notification when llm_models table changes.
     Listeners can auto-rebuild config.yaml and restart LiteLLM.

     Usage:
       -- In Python:
       conn.execute("LISTEN llm_models_changed")
       for notification in conn.notifications():
           subprocess.run(["python", "config/build_config_from_db.py"])
           subprocess.run(["docker", "restart", "llm-gateway-litellm"])';

-- Apply trigger
DROP TRIGGER IF EXISTS llm_models_change_trigger ON llm_models;
CREATE TRIGGER llm_models_change_trigger
    AFTER INSERT OR UPDATE OR DELETE ON llm_models
    FOR EACH ROW
    EXECUTE FUNCTION notify_llm_models_change();

-- ============================================================================
-- VIEWS
-- ============================================================================

CREATE OR REPLACE VIEW group_policies AS
SELECT
    g.id as group_id, g.group_name, g.parent_group_id, g.depth_level,
    p.policy_name, p.daily_token_limit, p.monthly_token_limit,
    p.over_limit_action, p.rpm_limit,
    p.model_token_limits, p.transformation_chain, p.enable_model_transformation,
    p.daily_cost_limit, p.monthly_cost_limit, p.enable_peak_detection,
    p.peak_rpm_limit, p.daily_token_cap,
    COUNT(DISTINCT u.id) as member_count
FROM groups g
LEFT JOIN usage_policies p ON g.policy_id = p.id
LEFT JOIN users u ON u.group_id = g.id
GROUP BY g.id, g.group_name, g.parent_group_id, g.depth_level,
    p.policy_name, p.daily_token_limit, p.monthly_token_limit,
    p.over_limit_action, p.rpm_limit,
    p.model_token_limits, p.transformation_chain, p.enable_model_transformation,
    p.daily_cost_limit, p.monthly_cost_limit, p.enable_peak_detection,
    p.peak_rpm_limit, p.daily_token_cap
ORDER BY g.depth_level, g.group_name;

CREATE OR REPLACE VIEW user_roles_overview AS
SELECT u.id, u.username, u.email, u.name, u.role,
    g.group_name, a.agent_name, u.is_active
FROM users u
LEFT JOIN groups g ON u.group_id = g.id
LEFT JOIN agents a ON u.agent_id = a.id
ORDER BY u.role DESC, u.created_at DESC;

CREATE OR REPLACE VIEW daily_usage_by_group AS
SELECT
    group_id, g.group_name,
    DATE(l.created_at) as usage_date,
    SUM(total_tokens) as total_tokens,
    COUNT(DISTINCT user_id) as active_users,
    COUNT(*) as request_count
FROM token_usage_logs l
LEFT JOIN groups g ON l.group_id = g.id
GROUP BY group_id, g.group_name, DATE(l.created_at);

-- ============================================================================
-- MIGRATION 006 COMMENTS: Budget-Based Rate Limiting
-- ============================================================================

COMMENT ON COLUMN usage_policies.transformation_chain IS
'JSONB array of model transformation rules.
Supports two formats:
1. Simple: ["model1", "model2", "model3"]
2. Budget-aware: [{"model": "model1", "budget_threshold_pct": 50}, {"model": "model2"}]

When budget_threshold_pct is specified, the model is only available when budget usage < threshold.
Example: {"model": "claude-opus-4", "budget_threshold_pct": 50} means opus is blocked at 50%+ budget usage.';

COMMENT ON COLUMN usage_policies.budget_over_action IS
'Action to take when user approaches budget limit (80%+):
- BLOCK: Hard block all requests (429 error)
- BLOCK_WITH_SUGGESTION: Block with suggested free models
- AUTO_TRANSFORM: Automatically route to cheaper models based on transformation_chain
- FALLBACK_FREE: Only allow free models (llama, mistral)
- RPM_THROTTLE: Apply requests-per-minute throttling
- INHERIT_COST: Use cost_over_limit_action instead';

COMMENT ON COLUMN global_config.budget_warning_threshold_1 IS
'First budget warning threshold (default: 80%).
When user cost reaches this percentage, X-Budget-Warning header is added with "warning" status.';

COMMENT ON COLUMN global_config.budget_warning_threshold_2 IS
'Second budget warning threshold (default: 90%).
When user cost reaches this percentage, X-Budget-Warning header is added with "critical" status.';
