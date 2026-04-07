-- Migration 002: Add Team Roles and Permissions
-- Adds role-based access control and team-based API permissions

-- ============================================================================
-- Add role column to users table
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'role'
    ) THEN
        ALTER TABLE users ADD COLUMN role VARCHAR(20) DEFAULT 'user'
            CHECK (role IN ('user', 'team_admin', 'sys_admin'));

        COMMENT ON COLUMN users.role IS 'User role: user (default), team_admin (manage team), sys_admin (global admin)';
    END IF;
END $$;

-- ============================================================================
-- Add email column to users table (for SSO integration)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'email'
    ) THEN
        ALTER TABLE users ADD COLUMN email VARCHAR(255);
        CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
    END IF;
END $$;

-- ============================================================================
-- Add name column to users table (for display purposes)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'name'
    ) THEN
        ALTER TABLE users ADD COLUMN name VARCHAR(255);
    END IF;
END $$;

-- ============================================================================
-- Extend teams table with API permissions
-- ============================================================================
DO $$
BEGIN
    -- Allowed models (JSON array of model names)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'teams' AND column_name = 'allowed_models'
    ) THEN
        ALTER TABLE teams ADD COLUMN allowed_models JSONB DEFAULT '[]'::jsonb;
        COMMENT ON COLUMN teams.allowed_models IS 'JSON array of allowed model names. Empty array = all models allowed';
    END IF;

    -- Allowed routes (JSON array of route patterns)
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'teams' AND column_name = 'allowed_routes'
    ) THEN
        ALTER TABLE teams ADD COLUMN allowed_routes JSONB DEFAULT '[]'::jsonb;
        COMMENT ON COLUMN teams.allowed_routes IS 'JSON array of allowed API route patterns. Empty array = all routes allowed';
    END IF;

    -- Team description
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'teams' AND column_name = 'description'
    ) THEN
        ALTER TABLE teams ADD COLUMN description TEXT;
    END IF;

    -- Team active status
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'teams' AND column_name = 'is_active'
    ) THEN
        ALTER TABLE teams ADD COLUMN is_active BOOLEAN DEFAULT TRUE;
    END IF;
END $$;

-- ============================================================================
-- Create team usage tracking view
-- ============================================================================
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

-- ============================================================================
-- Create team policy overview view
-- ============================================================================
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

-- ============================================================================
-- Create user roles overview view
-- ============================================================================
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

-- ============================================================================
-- Update sample data with team policies
-- ============================================================================

-- Add team-specific policies
INSERT INTO usage_policies (policy_name, use_daily_limit, use_monthly_limit, daily_token_limit, monthly_token_limit, over_limit_action, fallback_model)
VALUES
    ('engineering_team_policy', TRUE, TRUE, 5000000, 150000000, 'FALLBACK', 'claude-3-5-haiku-20241022'),
    ('data_science_team_policy', TRUE, TRUE, 8000000, 240000000, 'FALLBACK', 'llama-3-8b'),
    ('customer_success_policy', TRUE, TRUE, 2000000, 60000000, 'BLOCK', NULL)
ON CONFLICT (policy_name) DO NOTHING;

-- Create sample teams with different policies and permissions
INSERT INTO teams (id, team_name, description, policy_id, allowed_models, allowed_routes, is_active)
VALUES
    -- Engineering team: Can use all models, high token limit
    ('11111111-e89b-12d3-a456-426614174000'::UUID,
     'Engineering',
     'Core engineering team - full access',
     (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1),
     '[]'::jsonb,  -- Empty = all models allowed
     '[]'::jsonb,  -- Empty = all routes allowed
     TRUE),

    -- Data Science team: Can use specific models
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
     TRUE)
ON CONFLICT (id) DO NOTHING;

-- Update existing Engineering Team if it exists
UPDATE teams
SET
    description = 'Legacy engineering team',
    policy_id = (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1),
    allowed_models = '[]'::jsonb,
    allowed_routes = '[]'::jsonb,
    is_active = TRUE
WHERE id = '123e4567-e89b-12d3-a456-426614174000'::UUID;

-- Create sample users with different roles
INSERT INTO users (id, username, email, name, team_id, role, api_key_hash, is_active)
VALUES
    -- System admin
    ('00000000-0000-0000-0000-000000000001'::UUID,
     'admin',
     'admin@company.com',
     'System Administrator',
     NULL,
     'sys_admin',
     'admin_key_hash_placeholder_' || md5(random()::text),
     TRUE),

    -- Engineering team admin
    ('00000000-0000-0000-0000-000000000002'::UUID,
     'eng_team_admin',
     'eng-admin@company.com',
     'Engineering Team Lead',
     '11111111-e89b-12d3-a456-426614174000'::UUID,
     'team_admin',
     'eng_admin_key_hash_' || md5(random()::text),
     TRUE),

    -- Data Science team admin
    ('00000000-0000-0000-0000-000000000003'::UUID,
     'ds_team_admin',
     'ds-admin@company.com',
     'Data Science Lead',
     '22222222-e89b-12d3-a456-426614174000'::UUID,
     'team_admin',
     'ds_admin_key_hash_' || md5(random()::text),
     TRUE),

    -- Regular user in Engineering team
    ('00000000-0000-0000-0000-000000000004'::UUID,
     'eng_user1',
     'eng-user1@company.com',
     'Engineering Developer 1',
     '11111111-e89b-12d3-a456-426614174000'::UUID,
     'user',
     'eng_user1_key_hash_' || md5(random()::text),
     TRUE),

    -- Regular user in Data Science team
    ('00000000-0000-0000-0000-000000000005'::UUID,
     'ds_user1',
     'ds-user1@company.com',
     'Data Scientist 1',
     '22222222-e89b-12d3-a456-426614174000'::UUID,
     'user',
     'ds_user1_key_hash_' || md5(random()::text),
     TRUE)
ON CONFLICT (id) DO NOTHING;

-- ============================================================================
-- Create index for role-based queries
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
CREATE INDEX IF NOT EXISTS idx_teams_is_active ON teams(is_active);

-- ============================================================================
-- Summary
-- ============================================================================
-- This migration adds:
-- 1. User roles: user, team_admin, sys_admin
-- 2. Team-based API permissions: allowed_models, allowed_routes (JSONB)
-- 3. Team usage tracking views
-- 4. Sample data for 3 teams with different policies and permissions
-- 5. Sample users with different roles
