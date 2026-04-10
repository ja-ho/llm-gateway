-- LLM Gateway Database Schema Initialization
-- PostgreSQL 12+
-- Includes team management, role-based access control, and API permissions

-- Create separate database for LiteLLM Prisma
SELECT 'CREATE DATABASE litellm_db'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'litellm_db')\gexec

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ============================================================================
-- POLICIES TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS usage_policies (
    id SERIAL PRIMARY KEY,
    policy_name VARCHAR(50) NOT NULL UNIQUE,
    use_daily_limit BOOLEAN DEFAULT FALSE,
    use_monthly_limit BOOLEAN DEFAULT FALSE,
    daily_token_limit BIGINT,
    monthly_token_limit BIGINT,
    over_limit_action VARCHAR(20) DEFAULT 'BLOCK' CHECK (over_limit_action IN ('BLOCK', 'FALLBACK')),
    fallback_model VARCHAR(50) DEFAULT 'claude-3-haiku-20240307',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- GLOBAL CONFIG TABLE (Single Row)
-- ============================================================================
CREATE TABLE IF NOT EXISTS global_config (
    config_id SERIAL PRIMARY KEY,
    use_global_daily_limit BOOLEAN DEFAULT TRUE,
    use_global_monthly_limit BOOLEAN DEFAULT TRUE,
    global_daily_limit BIGINT,
    global_monthly_limit BIGINT,
    global_over_limit_action VARCHAR(20) DEFAULT 'BLOCK' CHECK (global_over_limit_action IN ('BLOCK', 'FALLBACK')),
    global_fallback_model VARCHAR(50) DEFAULT 'claude-3-haiku-20240307',
    system_pause BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- TEAMS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS teams (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    team_name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT,
    policy_id INT REFERENCES usage_policies(id) ON DELETE SET NULL,
    allowed_models JSONB DEFAULT '[]'::jsonb,
    allowed_routes JSONB DEFAULT '[]'::jsonb,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON COLUMN teams.allowed_models IS 'JSON array of allowed model names. Empty array = all models allowed';
COMMENT ON COLUMN teams.allowed_routes IS 'JSON array of allowed API route patterns. Empty array = all routes allowed';

-- ============================================================================
-- AGENTS TABLE
-- Represents applications/services that call the LLM Gateway proxy
-- ============================================================================
CREATE TABLE IF NOT EXISTS agents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_name VARCHAR(100) NOT NULL UNIQUE,
    agent_type VARCHAR(50) NOT NULL CHECK (agent_type IN ('internal_model_agent', 'external_model_agent')),
    description TEXT,
    policy_id INT REFERENCES usage_policies(id) ON DELETE SET NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- USERS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    username VARCHAR(100),
    email VARCHAR(255),
    name VARCHAR(255),
    team_id UUID REFERENCES teams(id) ON DELETE SET NULL,
    agent_id UUID REFERENCES agents(id) ON DELETE SET NULL,
    role VARCHAR(20) DEFAULT 'user' CHECK (role IN ('user', 'team_admin', 'sys_admin')),
    api_key_hash VARCHAR(255) UNIQUE NOT NULL,
    policy_id INT REFERENCES usage_policies(id) ON DELETE SET NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON COLUMN users.role IS 'User role: user (default), team_admin (manage team), sys_admin (global admin)';

-- ============================================================================
-- TOKEN USAGE LOGS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS token_usage_logs (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    team_id UUID REFERENCES teams(id) ON DELETE SET NULL,
    agent_id UUID REFERENCES agents(id) ON DELETE SET NULL,
    requested_model VARCHAR(50) NOT NULL,
    executed_model VARCHAR(50) NOT NULL,
    prompt_tokens INT NOT NULL DEFAULT 0,
    completion_tokens INT NOT NULL DEFAULT 0,
    total_tokens INT NOT NULL DEFAULT 0,
    is_redirected BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================================
-- INDEXES for Performance
-- ============================================================================
-- Users table
CREATE INDEX IF NOT EXISTS idx_users_api_key_hash ON users(api_key_hash);
CREATE INDEX IF NOT EXISTS idx_users_team_id ON users(team_id);
CREATE INDEX IF NOT EXISTS idx_users_agent_id ON users(agent_id);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);

-- Teams table
CREATE INDEX IF NOT EXISTS idx_teams_is_active ON teams(is_active);

-- Agents table
CREATE INDEX IF NOT EXISTS idx_agents_agent_name ON agents(agent_name);
CREATE INDEX IF NOT EXISTS idx_agents_agent_type ON agents(agent_type);

-- Logs table (critical for analytics queries)
CREATE INDEX IF NOT EXISTS idx_logs_user_id ON token_usage_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_logs_team_id ON token_usage_logs(team_id);
CREATE INDEX IF NOT EXISTS idx_logs_agent_id ON token_usage_logs(agent_id);
CREATE INDEX IF NOT EXISTS idx_logs_created_at ON token_usage_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_user_created ON token_usage_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_team_created ON token_usage_logs(team_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_agent_created ON token_usage_logs(agent_id, created_at DESC);

-- ============================================================================
-- SAMPLE DATA for Testing
-- ============================================================================

-- Insert default global config
INSERT INTO global_config (
    config_id,
    use_global_daily_limit,
    use_global_monthly_limit,
    global_daily_limit,
    global_monthly_limit,
    global_over_limit_action,
    global_fallback_model,
    system_pause
) VALUES (
    1,
    TRUE,
    TRUE,
    10000000,  -- 10M tokens per day (adjust based on your budget)
    300000000, -- 300M tokens per month
    'BLOCK',
    'claude-3-haiku-20240307',
    FALSE
) ON CONFLICT (config_id) DO NOTHING;

-- Create sample policies
INSERT INTO usage_policies (policy_name, use_daily_limit, use_monthly_limit, daily_token_limit, monthly_token_limit, over_limit_action, fallback_model)
VALUES
    -- Team-specific policies
    ('engineering_team_policy', TRUE, TRUE, 5000000, 150000000, 'FALLBACK', 'claude-3-5-haiku-20241022'),
    ('data_science_team_policy', TRUE, TRUE, 8000000, 240000000, 'FALLBACK', 'llama-3-8b'),
    ('customer_success_policy', TRUE, TRUE, 2000000, 60000000, 'BLOCK', NULL),

    -- Agent-specific policies
    ('external_model_block', TRUE, TRUE, 1000000, 30000000, 'BLOCK', NULL),
    ('internal_model_fallback', TRUE, TRUE, 6000000, 180000000, 'FALLBACK', 'llama-3-8b'),

    -- Legacy policies for backward compatibility
    ('free_tier', TRUE, TRUE, 50000, 1000000, 'BLOCK', 'claude-3-haiku-20240307'),
    ('standard_tier', TRUE, TRUE, 200000, 5000000, 'FALLBACK', 'claude-3-haiku-20240307'),
    ('premium_tier', TRUE, TRUE, 1000000, 30000000, 'FALLBACK', 'claude-3-5-haiku-20241022'),
    ('unlimited', FALSE, FALSE, NULL, NULL, 'BLOCK', NULL)
ON CONFLICT (policy_name) DO NOTHING;

-- Create sample teams with different policies and permissions
INSERT INTO teams (id, team_name, description, policy_id, allowed_models, allowed_routes, is_active)
VALUES
    -- Engineering team: Full access
    ('11111111-e89b-12d3-a456-426614174000'::UUID,
     'Engineering',
     'Core engineering team - full access',
     (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1),
     '[]'::jsonb,  -- Empty = all models allowed
     '[]'::jsonb,  -- Empty = all routes allowed
     TRUE),

    -- Data Science team: Specific models only
    ('22222222-e89b-12d3-a456-426614174000'::UUID,
     'Data Science',
     'Data science team - AI/ML models only',
     (SELECT id FROM usage_policies WHERE policy_name = 'data_science_team_policy' LIMIT 1),
     '["claude-3-5-sonnet-20241022", "claude-3-opus-20240229", "llama-3-70b", "llama-3-8b"]'::jsonb,
     '["/v1/chat/completions", "/v1/embeddings"]'::jsonb,
     TRUE),

    -- Customer Success team: Limited access
    ('33333333-e89b-12d3-a456-426614174000'::UUID,
     'Customer Success',
     'Customer success team - limited to customer-facing models',
     (SELECT id FROM usage_policies WHERE policy_name = 'customer_success_policy' LIMIT 1),
     '["claude-3-5-haiku-20241022", "claude-3-haiku-20240307"]'::jsonb,
     '["/v1/chat/completions"]'::jsonb,
     TRUE),

    -- Legacy team for backward compatibility
    ('123e4567-e89b-12d3-a456-426614174000'::UUID,
     'Legacy Team',
     'Legacy engineering team (for existing data)',
     (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1),
     '[]'::jsonb,
     '[]'::jsonb,
     TRUE)
ON CONFLICT (id) DO NOTHING;

-- Create sample agents
INSERT INTO agents (id, agent_name, agent_type, description, policy_id, is_active)
VALUES
    -- External model agent (blocks on limit exceeded)
    ('a1111111-e89b-12d3-a456-426614174000'::UUID,
     'customer-support-chatbot',
     'external_model_agent',
     'Customer-facing chatbot using external paid models (Bedrock, OpenAI)',
     (SELECT id FROM usage_policies WHERE policy_name = 'external_model_block' LIMIT 1),
     TRUE),

    -- Internal model agent (fallback to lightweight model)
    ('a2222222-e89b-12d3-a456-426614174000'::UUID,
     'slack-bot',
     'internal_model_agent',
     'Internal Slack bot using self-hosted vLLM models',
     (SELECT id FROM usage_policies WHERE policy_name = 'internal_model_fallback' LIMIT 1),
     TRUE),

    ('a3333333-e89b-12d3-a456-426614174000'::UUID,
     'recommendation-engine',
     'internal_model_agent',
     'Product recommendation engine using internal models',
     (SELECT id FROM usage_policies WHERE policy_name = 'internal_model_fallback' LIMIT 1),
     TRUE),

    ('a4444444-e89b-12d3-a456-426614174000'::UUID,
     'data-analysis-agent',
     'external_model_agent',
     'Data analysis agent using Claude Opus for complex reasoning',
     (SELECT id FROM usage_policies WHERE policy_name = 'external_model_block' LIMIT 1),
     TRUE)
ON CONFLICT (id) DO NOTHING;

-- Create sample users with different roles
INSERT INTO users (id, username, email, name, team_id, agent_id, role, api_key_hash, is_active)
VALUES
    -- System admin
    ('00000000-0000-0000-0000-000000000001'::UUID,
     'admin',
     'admin@company.com',
     'System Administrator',
     NULL,
     NULL,
     'sys_admin',
     'admin_key_hash_placeholder_' || md5(random()::text),
     TRUE),

    -- Team admins
    ('00000000-0000-0000-0000-000000000002'::UUID,
     'eng_team_admin',
     'eng-admin@company.com',
     'Engineering Team Lead',
     '11111111-e89b-12d3-a456-426614174000'::UUID,
     NULL,
     'team_admin',
     'eng_admin_key_hash_' || md5(random()::text),
     TRUE),

    ('00000000-0000-0000-0000-000000000003'::UUID,
     'ds_team_admin',
     'ds-admin@company.com',
     'Data Science Lead',
     '22222222-e89b-12d3-a456-426614174000'::UUID,
     NULL,
     'team_admin',
     'ds_admin_key_hash_' || md5(random()::text),
     TRUE),

    -- Regular users
    ('00000000-0000-0000-0000-000000000004'::UUID,
     'eng_user1',
     'eng-user1@company.com',
     'Engineering Developer 1',
     '11111111-e89b-12d3-a456-426614174000'::UUID,
     NULL,
     'user',
     'eng_user1_key_hash_' || md5(random()::text),
     TRUE),

    ('00000000-0000-0000-0000-000000000005'::UUID,
     'ds_user1',
     'ds-user1@company.com',
     'Data Scientist 1',
     '22222222-e89b-12d3-a456-426614174000'::UUID,
     NULL,
     'user',
     'ds_user1_key_hash_' || md5(random()::text),
     TRUE),

    -- Legacy API key users (agent-based)
    ('223e4567-e89b-12d3-a456-426614174000'::UUID,
     'customer_chatbot_key',
     NULL,
     'Customer Chatbot API Key',
     '123e4567-e89b-12d3-a456-426614174000'::UUID,
     'a1111111-e89b-12d3-a456-426614174000'::UUID,
     'user',
     '1f7e33f25feda1f8e8b6d1f9e6e6f30c0a2e1f4c7b3a5f9e8c7d6e5f4a3b2c1d0',
     TRUE),

    ('323e4567-e89b-12d3-a456-426614174000'::UUID,
     'slack_bot_key',
     NULL,
     'Slack Bot API Key',
     '123e4567-e89b-12d3-a456-426614174000'::UUID,
     'a2222222-e89b-12d3-a456-426614174000'::UUID,
     'user',
     '2a8f44b36f9e4c5d7e1a3b2c9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e',
     TRUE)
ON CONFLICT (id) DO NOTHING;

-- ============================================================================
-- FUNCTIONS for Auto-Update Timestamps
-- ============================================================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Apply triggers
DROP TRIGGER IF EXISTS update_usage_policies_updated_at ON usage_policies;
CREATE TRIGGER update_usage_policies_updated_at
    BEFORE UPDATE ON usage_policies
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_global_config_updated_at ON global_config;
CREATE TRIGGER update_global_config_updated_at
    BEFORE UPDATE ON global_config
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_teams_updated_at ON teams;
CREATE TRIGGER update_teams_updated_at
    BEFORE UPDATE ON teams
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_agents_updated_at ON agents;
CREATE TRIGGER update_agents_updated_at
    BEFORE UPDATE ON agents
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_users_updated_at ON users;
CREATE TRIGGER update_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- VIEWS for Analytics Dashboard
-- ============================================================================

-- Daily usage summary by user
CREATE OR REPLACE VIEW daily_usage_by_user AS
SELECT
    user_id,
    u.username,
    DATE(l.created_at) as usage_date,
    SUM(total_tokens) as total_tokens,
    SUM(prompt_tokens) as total_prompt_tokens,
    SUM(completion_tokens) as total_completion_tokens,
    COUNT(*) as request_count,
    SUM(CASE WHEN is_redirected THEN 1 ELSE 0 END) as redirected_count
FROM token_usage_logs l
LEFT JOIN users u ON l.user_id = u.id
GROUP BY user_id, u.username, DATE(l.created_at);

-- Daily usage summary by team
CREATE OR REPLACE VIEW daily_usage_by_team AS
SELECT
    team_id,
    t.team_name,
    DATE(l.created_at) as usage_date,
    SUM(total_tokens) as total_tokens,
    SUM(prompt_tokens) as total_prompt_tokens,
    SUM(completion_tokens) as total_completion_tokens,
    COUNT(*) as request_count,
    COUNT(DISTINCT user_id) as active_users,
    SUM(CASE WHEN is_redirected THEN 1 ELSE 0 END) as fallback_count,
    p.daily_token_limit,
    p.monthly_token_limit,
    p.over_limit_action
FROM token_usage_logs l
LEFT JOIN teams t ON l.team_id = t.id
LEFT JOIN usage_policies p ON t.policy_id = p.id
GROUP BY team_id, t.team_name, DATE(l.created_at), p.daily_token_limit, p.monthly_token_limit, p.over_limit_action;

-- Monthly usage summary by team
CREATE OR REPLACE VIEW monthly_usage_by_team AS
SELECT
    team_id,
    t.team_name,
    DATE_TRUNC('month', l.created_at) as usage_month,
    SUM(total_tokens) as total_tokens,
    COUNT(DISTINCT user_id) as active_users,
    COUNT(*) as request_count
FROM token_usage_logs l
LEFT JOIN teams t ON l.team_id = t.id
GROUP BY team_id, t.team_name, DATE_TRUNC('month', l.created_at);

-- Team policies overview
CREATE OR REPLACE VIEW team_policies AS
SELECT
    t.id as team_id,
    t.team_name,
    t.description,
    t.is_active,
    t.allowed_models,
    t.allowed_routes,
    p.policy_name,
    p.daily_token_limit,
    p.monthly_token_limit,
    p.over_limit_action,
    p.fallback_model,
    COUNT(DISTINCT u.id) as member_count
FROM teams t
LEFT JOIN usage_policies p ON t.policy_id = p.id
LEFT JOIN users u ON u.team_id = t.id
GROUP BY t.id, t.team_name, t.description, t.is_active, t.allowed_models, t.allowed_routes,
         p.policy_name, p.daily_token_limit, p.monthly_token_limit, p.over_limit_action, p.fallback_model
ORDER BY t.team_name;

-- User roles overview
CREATE OR REPLACE VIEW user_roles_overview AS
SELECT
    u.id as user_id,
    u.username,
    u.email,
    u.name,
    u.role,
    t.team_name,
    a.agent_name,
    u.is_active,
    u.created_at
FROM users u
LEFT JOIN teams t ON u.team_id = t.id
LEFT JOIN agents a ON u.agent_id = a.id
ORDER BY u.role DESC, u.created_at DESC;

-- Model usage statistics
CREATE OR REPLACE VIEW model_usage_stats AS
SELECT
    executed_model,
    COUNT(*) as request_count,
    SUM(total_tokens) as total_tokens,
    AVG(total_tokens) as avg_tokens_per_request,
    SUM(CASE WHEN is_redirected THEN 1 ELSE 0 END) as fallback_count
FROM token_usage_logs
GROUP BY executed_model
ORDER BY total_tokens DESC;

-- Daily usage summary by agent
CREATE OR REPLACE VIEW daily_usage_by_agent AS
SELECT
    agent_id,
    a.agent_name,
    a.agent_type,
    DATE(l.created_at) as usage_date,
    SUM(total_tokens) as total_tokens,
    SUM(prompt_tokens) as total_prompt_tokens,
    SUM(completion_tokens) as total_completion_tokens,
    COUNT(*) as request_count,
    SUM(CASE WHEN is_redirected THEN 1 ELSE 0 END) as fallback_count,
    p.daily_token_limit,
    p.over_limit_action,
    p.fallback_model
FROM token_usage_logs l
LEFT JOIN agents a ON l.agent_id = a.id
LEFT JOIN usage_policies p ON a.policy_id = p.id
GROUP BY agent_id, a.agent_name, a.agent_type, DATE(l.created_at), p.daily_token_limit, p.over_limit_action, p.fallback_model;

-- Agent policies overview
CREATE OR REPLACE VIEW agent_policies AS
SELECT
    a.id as agent_id,
    a.agent_name,
    a.agent_type,
    a.is_active,
    p.policy_name,
    p.daily_token_limit,
    p.monthly_token_limit,
    p.over_limit_action,
    p.fallback_model
FROM agents a
LEFT JOIN usage_policies p ON a.policy_id = p.id
ORDER BY a.agent_type, a.agent_name;
