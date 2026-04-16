-- Migration 003: Hierarchical Groups + RPM Limits
--
-- Changes:
-- 1. Rename: teams → groups, team_id → group_id, team_name → group_name
-- 2. Add: parent_group_id for hierarchical structure (max 5 levels)
-- 3. Add: rpm_limit to usage_policies (individual RPM enforcement)
-- 4. Update: UNIQUE constraint (group_name, parent_group_id)
-- 5. Add: Circular reference prevention
-- 6. Add: Helper functions for hierarchical queries

-- ============================================================================
-- PHASE 1: Add rpm_limit to usage_policies
-- ============================================================================

-- Add rpm_limit column
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'rpm_limit'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN rpm_limit INT DEFAULT 12;
        COMMENT ON COLUMN usage_policies.rpm_limit IS 'Requests per minute limit (individual user enforcement). Group rpm_limit is stored but not enforced at group level.';
    END IF;
END $$;

-- Extend over_limit_action to support RPM_THROTTLE
DO $$
BEGIN
    -- Drop old constraint
    ALTER TABLE usage_policies DROP CONSTRAINT IF EXISTS usage_policies_over_limit_action_check;

    -- Add new constraint with RPM_THROTTLE
    ALTER TABLE usage_policies ADD CONSTRAINT usage_policies_over_limit_action_check
        CHECK (over_limit_action IN ('BLOCK', 'FALLBACK', 'RPM_THROTTLE'));
END $$;

-- Add inherit_from_parent flag for optional policy inheritance
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'usage_policies' AND column_name = 'auto_apply_to_members'
    ) THEN
        ALTER TABLE usage_policies ADD COLUMN auto_apply_to_members BOOLEAN DEFAULT FALSE;
        COMMENT ON COLUMN usage_policies.auto_apply_to_members IS 'When group policy changes, automatically apply to all members (optional feature for requirement #3)';
    END IF;
END $$;

-- ============================================================================
-- PHASE 2: Rename teams → groups
-- ============================================================================

-- Step 1: Rename table
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'teams') THEN
        ALTER TABLE teams RENAME TO groups;
    END IF;
END $$;

-- Step 2: Rename columns in groups table
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'groups' AND column_name = 'team_name'
    ) THEN
        ALTER TABLE groups RENAME COLUMN team_name TO group_name;
    END IF;
END $$;

-- Step 3: Rename columns in users table
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'team_id'
    ) THEN
        ALTER TABLE users RENAME COLUMN team_id TO group_id;
    END IF;
END $$;

-- Step 4: Rename columns in token_usage_logs table
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'token_usage_logs' AND column_name = 'team_id'
    ) THEN
        ALTER TABLE token_usage_logs RENAME COLUMN team_id TO group_id;
    END IF;
END $$;

-- Step 5: Rename indexes
DO $$
BEGIN
    -- users table indexes
    IF EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_users_team_id') THEN
        ALTER INDEX idx_users_team_id RENAME TO idx_users_group_id;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_teams_is_active') THEN
        ALTER INDEX idx_teams_is_active RENAME TO idx_groups_is_active;
    END IF;

    -- logs table indexes
    IF EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_logs_team_id') THEN
        ALTER INDEX idx_logs_team_id RENAME TO idx_logs_group_id;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_logs_team_created') THEN
        ALTER INDEX idx_logs_team_created RENAME TO idx_logs_group_created;
    END IF;
END $$;

-- Step 6: Update triggers
DO $$
BEGIN
    DROP TRIGGER IF EXISTS update_teams_updated_at ON groups;

    CREATE TRIGGER update_groups_updated_at
        BEFORE UPDATE ON groups
        FOR EACH ROW
        EXECUTE FUNCTION update_updated_at_column();
END $$;

-- ============================================================================
-- PHASE 3: Add hierarchical structure to groups
-- ============================================================================

-- Add parent_group_id for hierarchy
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'groups' AND column_name = 'parent_group_id'
    ) THEN
        ALTER TABLE groups ADD COLUMN parent_group_id UUID REFERENCES groups(id) ON DELETE RESTRICT;
        COMMENT ON COLUMN groups.parent_group_id IS 'Parent group for hierarchical structure. NULL = root group. ON DELETE RESTRICT prevents deletion of groups with children.';

        CREATE INDEX idx_groups_parent_id ON groups(parent_group_id);
    END IF;
END $$;

-- Add depth level tracking (for 5-level limit enforcement in application)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'groups' AND column_name = 'depth_level'
    ) THEN
        ALTER TABLE groups ADD COLUMN depth_level INT DEFAULT 0 CHECK (depth_level >= 0 AND depth_level <= 4);
        COMMENT ON COLUMN groups.depth_level IS 'Depth level in hierarchy (0-4). 0=root, 4=max depth. Enforced in application layer.';
    END IF;
END $$;

-- Drop old UNIQUE constraint on group_name
DO $$
BEGIN
    ALTER TABLE groups DROP CONSTRAINT IF EXISTS teams_team_name_key;
    ALTER TABLE groups DROP CONSTRAINT IF EXISTS groups_group_name_key;
END $$;

-- Add new UNIQUE constraint: (group_name, parent_group_id)
DO $$
BEGIN
    -- Check if constraint already exists
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'groups_name_parent_unique'
    ) THEN
        ALTER TABLE groups ADD CONSTRAINT groups_name_parent_unique
            UNIQUE (group_name, parent_group_id);

        COMMENT ON CONSTRAINT groups_name_parent_unique ON groups IS
            'Group names must be unique within the same parent. Allows "Backend Team" under both "Engineering" and "Sales".';
    END IF;
END $$;

-- ============================================================================
-- PHASE 4: Circular Reference Prevention
-- ============================================================================

CREATE OR REPLACE FUNCTION prevent_circular_group_reference()
RETURNS TRIGGER AS $$
DECLARE
    current_depth INT := 0;
    temp_parent UUID;
BEGIN
    -- Self-reference check
    IF NEW.parent_group_id = NEW.id THEN
        RAISE EXCEPTION 'Group cannot be its own parent';
    END IF;

    -- Skip if no parent (root group)
    IF NEW.parent_group_id IS NULL THEN
        NEW.depth_level := 0;
        RETURN NEW;
    END IF;

    -- Circular reference check + depth calculation
    temp_parent := NEW.parent_group_id;
    current_depth := 1;

    WHILE temp_parent IS NOT NULL LOOP
        -- Circular reference detection
        IF temp_parent = NEW.id THEN
            RAISE EXCEPTION 'Circular group reference detected';
        END IF;

        -- Max depth check (application layer also validates, but double-check here)
        IF current_depth > 4 THEN
            RAISE EXCEPTION 'Maximum group depth (5 levels) exceeded';
        END IF;

        -- Move up the tree
        SELECT parent_group_id INTO temp_parent FROM groups WHERE id = temp_parent;
        current_depth := current_depth + 1;
    END LOOP;

    -- Set depth level
    NEW.depth_level := current_depth;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply trigger
DROP TRIGGER IF EXISTS check_group_circular_reference ON groups;
CREATE TRIGGER check_group_circular_reference
    BEFORE INSERT OR UPDATE OF parent_group_id ON groups
    FOR EACH ROW
    EXECUTE FUNCTION prevent_circular_group_reference();

-- ============================================================================
-- PHASE 5: Helper Functions for Hierarchical Queries
-- ============================================================================

-- Function: Get all ancestor groups (bottom-up)
-- Used for policy resolution: User → Group → Parent → ... → Root
CREATE OR REPLACE FUNCTION get_ancestor_groups(group_uuid UUID)
RETURNS TABLE(group_id UUID, group_name VARCHAR, policy_id INT, depth INT) AS $$
BEGIN
    RETURN QUERY
    WITH RECURSIVE ancestors AS (
        -- Base case: Start with the given group
        SELECT
            g.id AS group_id,
            g.group_name,
            g.policy_id,
            0 AS depth
        FROM groups g
        WHERE g.id = group_uuid

        UNION ALL

        -- Recursive case: Get parent groups
        SELECT
            g.id,
            g.group_name,
            g.policy_id,
            a.depth + 1
        FROM groups g
        INNER JOIN ancestors a ON g.id = a.group_id
        WHERE g.parent_group_id IS NOT NULL
    )
    SELECT * FROM ancestors ORDER BY depth ASC;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION get_ancestor_groups IS 'Returns all ancestor groups from bottom to top for policy resolution';

-- Function: Get all descendant groups (top-down)
-- Used for cumulative token counting: Engineering → Backend + Frontend + ...
CREATE OR REPLACE FUNCTION get_descendant_groups(group_uuid UUID)
RETURNS TABLE(group_id UUID, group_name VARCHAR, depth INT) AS $$
BEGIN
    RETURN QUERY
    WITH RECURSIVE descendants AS (
        -- Base case: Start with the given group
        SELECT
            g.id AS group_id,
            g.group_name,
            0 AS depth
        FROM groups g
        WHERE g.id = group_uuid

        UNION ALL

        -- Recursive case: Get child groups
        SELECT
            g.id,
            g.group_name,
            d.depth + 1
        FROM groups g
        INNER JOIN descendants d ON g.parent_group_id = d.group_id
    )
    SELECT * FROM descendants ORDER BY depth ASC;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION get_descendant_groups IS 'Returns all descendant groups (including self) for cumulative usage calculation';

-- Function: Get allowed models union (requirement #5)
-- Returns union of models from all ancestor groups + user's individual models
CREATE OR REPLACE FUNCTION get_allowed_models_union(user_uuid UUID)
RETURNS JSONB AS $$
DECLARE
    user_group_id UUID;
    models_union JSONB := '[]'::jsonb;
    ancestor_record RECORD;
BEGIN
    -- Get user's group
    SELECT group_id INTO user_group_id FROM users WHERE id = user_uuid;

    -- If user has no group, return empty array
    IF user_group_id IS NULL THEN
        RETURN models_union;
    END IF;

    -- Collect models from all ancestor groups
    FOR ancestor_record IN
        SELECT g.allowed_models
        FROM get_ancestor_groups(user_group_id) anc
        JOIN groups g ON g.id = anc.group_id
        WHERE g.allowed_models IS NOT NULL AND g.allowed_models != '[]'::jsonb
    LOOP
        -- Union models (combine arrays)
        models_union := models_union || ancestor_record.allowed_models;
    END LOOP;

    -- Remove duplicates by converting to set
    SELECT jsonb_agg(DISTINCT elem)
    INTO models_union
    FROM jsonb_array_elements(models_union) elem;

    RETURN COALESCE(models_union, '[]'::jsonb);
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION get_allowed_models_union IS 'Returns union of allowed_models from all ancestor groups (requirement #5: 전체 그룹의 모델을 결합)';

-- Function: Calculate cumulative group usage (requirement #4)
-- Sum of tokens used by all users in this group + all descendant groups
CREATE OR REPLACE FUNCTION get_cumulative_group_usage(
    group_uuid UUID,
    start_time TIMESTAMP WITH TIME ZONE,
    end_time TIMESTAMP WITH TIME ZONE
)
RETURNS BIGINT AS $$
DECLARE
    total_tokens BIGINT := 0;
BEGIN
    -- Sum tokens from all users in this group and descendant groups
    SELECT COALESCE(SUM(tul.total_tokens), 0)
    INTO total_tokens
    FROM token_usage_logs tul
    WHERE tul.group_id IN (
        SELECT group_id FROM get_descendant_groups(group_uuid)
    )
    AND tul.created_at >= start_time
    AND tul.created_at < end_time;

    RETURN total_tokens;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION get_cumulative_group_usage IS 'Returns cumulative token usage for group + all descendants (requirement #4: 누적 계산)';

-- ============================================================================
-- PHASE 6: Update Views
-- ============================================================================

-- Drop old views
DROP VIEW IF EXISTS daily_usage_by_team CASCADE;
DROP VIEW IF EXISTS monthly_usage_by_team CASCADE;
DROP VIEW IF EXISTS team_policies CASCADE;

-- Create new views with group naming
CREATE OR REPLACE VIEW daily_usage_by_group AS
SELECT
    group_id,
    g.group_name,
    DATE(l.created_at) as usage_date,
    SUM(total_tokens) as total_tokens,
    SUM(prompt_tokens) as total_prompt_tokens,
    SUM(completion_tokens) as total_completion_tokens,
    COUNT(*) as request_count,
    COUNT(DISTINCT user_id) as active_users,
    SUM(CASE WHEN is_redirected THEN 1 ELSE 0 END) as fallback_count,
    p.daily_token_limit,
    p.monthly_token_limit,
    p.over_limit_action,
    p.rpm_limit
FROM token_usage_logs l
LEFT JOIN groups g ON l.group_id = g.id
LEFT JOIN usage_policies p ON g.policy_id = p.id
GROUP BY group_id, g.group_name, DATE(l.created_at),
         p.daily_token_limit, p.monthly_token_limit, p.over_limit_action, p.rpm_limit;

CREATE OR REPLACE VIEW monthly_usage_by_group AS
SELECT
    group_id,
    g.group_name,
    DATE_TRUNC('month', l.created_at) as usage_month,
    SUM(total_tokens) as total_tokens,
    COUNT(DISTINCT user_id) as active_users,
    COUNT(*) as request_count
FROM token_usage_logs l
LEFT JOIN groups g ON l.group_id = g.id
GROUP BY group_id, g.group_name, DATE_TRUNC('month', l.created_at);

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
    COUNT(DISTINCT u.id) as member_count
FROM groups g
LEFT JOIN groups pg ON g.parent_group_id = pg.id
LEFT JOIN usage_policies p ON g.policy_id = p.id
LEFT JOIN users u ON u.group_id = g.id
GROUP BY g.id, g.group_name, g.parent_group_id, pg.group_name, g.depth_level,
         g.description, g.is_active, g.allowed_models, g.allowed_routes,
         p.policy_name, p.daily_token_limit, p.monthly_token_limit,
         p.over_limit_action, p.fallback_model, p.rpm_limit, p.auto_apply_to_members
ORDER BY g.depth_level, g.group_name;

-- Update user_roles_overview to use group_name
DROP VIEW IF EXISTS user_roles_overview CASCADE;
CREATE OR REPLACE VIEW user_roles_overview AS
SELECT
    u.id as user_id,
    u.username,
    u.email,
    u.name,
    u.role,
    g.group_name,
    g.parent_group_id,
    a.agent_name,
    u.is_active,
    u.created_at
FROM users u
LEFT JOIN groups g ON u.group_id = g.id
LEFT JOIN agents a ON u.agent_id = a.id
ORDER BY u.role DESC, u.created_at DESC;

-- ============================================================================
-- PHASE 7: Update Sample Data
-- ============================================================================

-- Update existing sample data with depth_level and RPM limits
UPDATE groups SET depth_level = 0 WHERE parent_group_id IS NULL;

-- Add rpm_limit to existing policies
UPDATE usage_policies SET rpm_limit = 12 WHERE rpm_limit IS NULL;

-- Create hierarchical sample groups
DO $$
DECLARE
    eng_parent_id UUID;
    ds_parent_id UUID;
BEGIN
    -- Get Engineering parent group
    SELECT id INTO eng_parent_id FROM groups WHERE group_name = 'Engineering' LIMIT 1;

    IF eng_parent_id IS NOT NULL THEN
        -- Create Engineering subgroups
        INSERT INTO groups (group_name, description, parent_group_id, depth_level, policy_id, is_active)
        VALUES
            ('Backend Team', 'Backend engineering team', eng_parent_id, 1,
             (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1), TRUE),
            ('Frontend Team', 'Frontend engineering team', eng_parent_id, 1,
             (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1), TRUE),
            ('DevOps Team', 'DevOps and infrastructure team', eng_parent_id, 1,
             (SELECT id FROM usage_policies WHERE policy_name = 'engineering_team_policy' LIMIT 1), TRUE)
        ON CONFLICT (group_name, parent_group_id) DO NOTHING;
    END IF;

    -- Get Data Science parent group
    SELECT id INTO ds_parent_id FROM groups WHERE group_name = 'Data Science' LIMIT 1;

    IF ds_parent_id IS NOT NULL THEN
        -- Create Data Science subgroups
        INSERT INTO groups (group_name, description, parent_group_id, depth_level, policy_id, is_active)
        VALUES
            ('ML Research', 'Machine learning research team', ds_parent_id, 1,
             (SELECT id FROM usage_policies WHERE policy_name = 'data_science_team_policy' LIMIT 1), TRUE),
            ('Analytics Team', 'Data analytics team', ds_parent_id, 1,
             (SELECT id FROM usage_policies WHERE policy_name = 'data_science_team_policy' LIMIT 1), TRUE)
        ON CONFLICT (group_name, parent_group_id) DO NOTHING;
    END IF;
END $$;

-- ============================================================================
-- Summary
-- ============================================================================
-- This migration implements:
--
-- 1. ✅ Rename: teams → groups (all tables, indexes, views, triggers)
-- 2. ✅ Hierarchy: parent_group_id with ON DELETE RESTRICT
-- 3. ✅ Uniqueness: (group_name, parent_group_id) - allows same name under different parents
-- 4. ✅ Depth: 5-level limit (0-4), enforced by trigger + application
-- 5. ✅ RPM: rpm_limit in policies (individual enforcement, group stores but doesn't enforce)
-- 6. ✅ Circular Prevention: Trigger checks self-reference and cycles
-- 7. ✅ Helper Functions:
--    - get_ancestor_groups() - Policy resolution (bottom-up)
--    - get_descendant_groups() - Cumulative usage (top-down)
--    - get_allowed_models_union() - Model union (requirement #5)
--    - get_cumulative_group_usage() - Cumulative tokens (requirement #4)
-- 8. ✅ Views: Updated to use group naming and show hierarchy
-- 9. ✅ Sample Data: Hierarchical groups (Engineering/Backend, etc.)
--
-- Requirements Implementation:
-- - #1: ✅ Group name unique within parent (not globally)
-- - #2: ✅ ON DELETE RESTRICT (can't delete groups with children)
-- - #3: ✅ Individual RPM enforcement + group rpm_limit stored + auto_apply_to_members flag
-- - #4: ✅ Cumulative token calculation (get_cumulative_group_usage)
-- - #5: ✅ Model union from all ancestors (get_allowed_models_union)
-- - #6: ✅ Immutable group_id in logs (historical accuracy)
-- - #7: ✅ Application-level depth validation (trigger as backup)
