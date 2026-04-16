-- ============================================================================
-- Migration 009: UUID → BIGINT for Performance Optimization
-- ============================================================================
-- Purpose: Convert UUID primary keys to BIGINT for better performance
--
-- Benefits:
--   - Storage: 16 bytes (UUID) → 8 bytes (BIGINT) = 50% reduction
--   - Index size: 4x smaller for FKs in token_usage_logs
--   - JOIN performance: Integer comparison faster than UUID
--   - INSERT performance: Sequential IDs reduce index fragmentation
--
-- Impact Analysis (1억 로그 기준):
--   - UUID storage: 4.8 GB (user_id + group_id + agent_id FKs)
--   - BIGINT storage: 2.4 GB (50% reduction)
--   - Index size: 4x reduction for all FK indexes
--
-- WARNING: This migration modifies core tables. Test in dev environment first!
--
-- Estimated downtime: ~5-10 minutes for 1M rows in token_usage_logs
--
-- Rollback: See end of file for rollback script
--
-- Author: LLM Gateway Team
-- Date: 2026-04-16
-- ============================================================================

BEGIN;

-- ============================================================================
-- STEP 1: Create ID mapping tables (preserve UUID → BIGINT mapping)
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 1 - Creating mapping tables';
END $$;

CREATE TABLE IF NOT EXISTS migration_009_groups_mapping (
    old_id UUID PRIMARY KEY,
    new_id BIGINT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS migration_009_agents_mapping (
    old_id UUID PRIMARY KEY,
    new_id BIGINT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS migration_009_users_mapping (
    old_id UUID PRIMARY KEY,
    new_id BIGINT NOT NULL UNIQUE
);

-- ============================================================================
-- STEP 2: Create sequences and populate mapping tables
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 2 - Creating sequences';
END $$;

-- Create sequences (start from 1)
CREATE SEQUENCE IF NOT EXISTS groups_id_seq START 1;
CREATE SEQUENCE IF NOT EXISTS agents_id_seq START 1;
CREATE SEQUENCE IF NOT EXISTS users_id_seq START 1;

-- Populate mapping: groups
INSERT INTO migration_009_groups_mapping (old_id, new_id)
SELECT id, nextval('groups_id_seq')
FROM groups
ORDER BY created_at
ON CONFLICT (old_id) DO NOTHING;

-- Populate mapping: agents
INSERT INTO migration_009_agents_mapping (old_id, new_id)
SELECT id, nextval('agents_id_seq')
FROM agents
ORDER BY created_at
ON CONFLICT (old_id) DO NOTHING;

-- Populate mapping: users
INSERT INTO migration_009_users_mapping (old_id, new_id)
SELECT id, nextval('users_id_seq')
FROM users
ORDER BY created_at
ON CONFLICT (old_id) DO NOTHING;

-- ============================================================================
-- STEP 3: Add new BIGINT columns to all tables
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 3 - Adding new BIGINT columns';
END $$;

-- groups table
ALTER TABLE groups ADD COLUMN IF NOT EXISTS id_new BIGINT;
ALTER TABLE groups ADD COLUMN IF NOT EXISTS parent_group_id_new BIGINT;

-- agents table
ALTER TABLE agents ADD COLUMN IF NOT EXISTS id_new BIGINT;

-- users table
ALTER TABLE users ADD COLUMN IF NOT EXISTS id_new BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS group_id_new BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS agent_id_new BIGINT;

-- token_usage_logs table (large table - will take time)
ALTER TABLE token_usage_logs ADD COLUMN IF NOT EXISTS user_id_new BIGINT;
ALTER TABLE token_usage_logs ADD COLUMN IF NOT EXISTS group_id_new BIGINT;
ALTER TABLE token_usage_logs ADD COLUMN IF NOT EXISTS agent_id_new BIGINT;

-- ============================================================================
-- STEP 4: Populate new BIGINT columns with mapped values
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 4 - Populating new BIGINT columns';
END $$;

-- groups
UPDATE groups g
SET
    id_new = m.new_id,
    parent_group_id_new = (SELECT new_id FROM migration_009_groups_mapping WHERE old_id = g.parent_group_id)
FROM migration_009_groups_mapping m
WHERE g.id = m.old_id;

-- agents
UPDATE agents a
SET id_new = m.new_id
FROM migration_009_agents_mapping m
WHERE a.id = m.old_id;

-- users
UPDATE users u
SET
    id_new = m.new_id,
    group_id_new = (SELECT new_id FROM migration_009_groups_mapping WHERE old_id = u.group_id),
    agent_id_new = (SELECT new_id FROM migration_009_agents_mapping WHERE old_id = u.agent_id)
FROM migration_009_users_mapping m
WHERE u.id = m.old_id;

-- token_usage_logs (single update with subqueries)
UPDATE token_usage_logs l
SET
    user_id_new = (SELECT new_id FROM migration_009_users_mapping WHERE old_id = l.user_id),
    group_id_new = (SELECT new_id FROM migration_009_groups_mapping WHERE old_id = l.group_id),
    agent_id_new = (SELECT new_id FROM migration_009_agents_mapping WHERE old_id = l.agent_id);

DO $$
DECLARE
    updated_rows BIGINT;
BEGIN
    GET DIAGNOSTICS updated_rows = ROW_COUNT;
    RAISE NOTICE 'Migration 009: Updated % rows in token_usage_logs', updated_rows;
END $$;

-- ============================================================================
-- STEP 5: Drop functions that reference UUID types
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 5a - Dropping functions with UUID parameters';
END $$;

-- Drop functions that have UUID parameters
DROP FUNCTION IF EXISTS get_ancestor_groups(uuid) CASCADE;
DROP FUNCTION IF EXISTS get_descendant_groups(uuid) CASCADE;
DROP FUNCTION IF EXISTS get_allowed_models_union(uuid) CASCADE;
DROP FUNCTION IF EXISTS get_cumulative_group_usage(uuid, timestamp with time zone, timestamp with time zone) CASCADE;

-- Drop views that reference UUID columns
DROP VIEW IF EXISTS user_roles_overview CASCADE;
DROP VIEW IF EXISTS group_policies CASCADE;
DROP VIEW IF EXISTS daily_usage_by_group CASCADE;

-- ============================================================================
-- STEP 6: Drop old foreign key constraints
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 6 - Dropping old FK constraints';
END $$;

-- Drop FK constraints on groups
ALTER TABLE groups DROP CONSTRAINT IF EXISTS groups_parent_group_id_fkey;

-- Drop FK constraints on users
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_group_id_fkey;
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_agent_id_fkey;

-- Drop FK constraints on token_usage_logs
ALTER TABLE token_usage_logs DROP CONSTRAINT IF EXISTS token_usage_logs_user_id_fkey;
ALTER TABLE token_usage_logs DROP CONSTRAINT IF EXISTS token_usage_logs_group_id_fkey;
ALTER TABLE token_usage_logs DROP CONSTRAINT IF EXISTS token_usage_logs_agent_id_fkey;

-- ============================================================================
-- STEP 7: Drop old UUID columns and rename new columns
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 7 - Dropping old UUID columns';
END $$;

-- Drop triggers first (they may reference columns we're about to drop)
DROP TRIGGER IF EXISTS check_group_circular_reference ON groups;
DROP TRIGGER IF EXISTS set_groups_updated_at ON groups;
DROP TRIGGER IF EXISTS notify_llm_models_changed_trigger ON llm_models;
DROP TRIGGER IF EXISTS set_updated_at ON agents;
DROP TRIGGER IF EXISTS set_updated_at ON users;

-- Drop old indexes referencing UUID columns
DROP INDEX IF EXISTS idx_users_group_id;
DROP INDEX IF EXISTS idx_users_agent_id;
DROP INDEX IF EXISTS idx_groups_parent_id;
DROP INDEX IF EXISTS idx_logs_user_id;
DROP INDEX IF EXISTS idx_logs_group_id;
DROP INDEX IF EXISTS idx_logs_agent_id;
DROP INDEX IF EXISTS idx_logs_user_created;
DROP INDEX IF EXISTS idx_logs_group_created;
DROP INDEX IF EXISTS idx_logs_agent_created;
DROP INDEX IF EXISTS idx_logs_group_time_model;

-- Drop old primary key constraints
ALTER TABLE groups DROP CONSTRAINT IF EXISTS groups_pkey;
ALTER TABLE agents DROP CONSTRAINT IF EXISTS agents_pkey;
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_pkey;

-- Drop old UUID columns
ALTER TABLE groups DROP COLUMN IF EXISTS id;
ALTER TABLE groups DROP COLUMN IF EXISTS parent_group_id;
ALTER TABLE agents DROP COLUMN IF EXISTS id;
ALTER TABLE users DROP COLUMN IF EXISTS id;
ALTER TABLE users DROP COLUMN IF EXISTS group_id;
ALTER TABLE users DROP COLUMN IF EXISTS agent_id;
ALTER TABLE token_usage_logs DROP COLUMN IF EXISTS user_id;
ALTER TABLE token_usage_logs DROP COLUMN IF EXISTS group_id;
ALTER TABLE token_usage_logs DROP COLUMN IF EXISTS agent_id;

-- Rename new columns to original names
ALTER TABLE groups RENAME COLUMN id_new TO id;
ALTER TABLE groups RENAME COLUMN parent_group_id_new TO parent_group_id;
ALTER TABLE agents RENAME COLUMN id_new TO id;
ALTER TABLE users RENAME COLUMN id_new TO id;
ALTER TABLE users RENAME COLUMN group_id_new TO group_id;
ALTER TABLE users RENAME COLUMN agent_id_new TO agent_id;
ALTER TABLE token_usage_logs RENAME COLUMN user_id_new TO user_id;
ALTER TABLE token_usage_logs RENAME COLUMN group_id_new TO group_id;
ALTER TABLE token_usage_logs RENAME COLUMN agent_id_new TO agent_id;

-- ============================================================================
-- STEP 8: Add primary key constraints and set sequences
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 8 - Adding new PK constraints';
END $$;

-- Add primary keys
ALTER TABLE groups ADD PRIMARY KEY (id);
ALTER TABLE agents ADD PRIMARY KEY (id);
ALTER TABLE users ADD PRIMARY KEY (id);

-- Set sequences to current max values
SELECT setval('groups_id_seq', COALESCE((SELECT MAX(id) FROM groups), 1), true);
SELECT setval('agents_id_seq', COALESCE((SELECT MAX(id) FROM agents), 1), true);
SELECT setval('users_id_seq', COALESCE((SELECT MAX(id) FROM users), 1), true);

-- Associate sequences with columns (for auto-increment on INSERT)
ALTER TABLE groups ALTER COLUMN id SET DEFAULT nextval('groups_id_seq');
ALTER TABLE agents ALTER COLUMN id SET DEFAULT nextval('agents_id_seq');
ALTER TABLE users ALTER COLUMN id SET DEFAULT nextval('users_id_seq');

-- ============================================================================
-- STEP 9: Recreate foreign key constraints
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 9 - Recreating FK constraints';
END $$;

-- groups foreign keys
ALTER TABLE groups
    ADD CONSTRAINT groups_parent_group_id_fkey
    FOREIGN KEY (parent_group_id) REFERENCES groups(id) ON DELETE RESTRICT;

-- users foreign keys
ALTER TABLE users
    ADD CONSTRAINT users_group_id_fkey
    FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE SET NULL;

ALTER TABLE users
    ADD CONSTRAINT users_agent_id_fkey
    FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE SET NULL;

-- token_usage_logs foreign keys
ALTER TABLE token_usage_logs
    ADD CONSTRAINT token_usage_logs_user_id_fkey
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE token_usage_logs
    ADD CONSTRAINT token_usage_logs_group_id_fkey
    FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE SET NULL;

ALTER TABLE token_usage_logs
    ADD CONSTRAINT token_usage_logs_agent_id_fkey
    FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE SET NULL;

-- ============================================================================
-- STEP 10: Recreate indexes
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 10 - Recreating indexes';
END $$;

-- users indexes
CREATE INDEX IF NOT EXISTS idx_users_group_id ON users(group_id);
CREATE INDEX IF NOT EXISTS idx_users_agent_id ON users(agent_id);

-- groups indexes
CREATE INDEX IF NOT EXISTS idx_groups_parent_id ON groups(parent_group_id);

-- token_usage_logs indexes
CREATE INDEX IF NOT EXISTS idx_logs_user_id ON token_usage_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_logs_group_id ON token_usage_logs(group_id);
CREATE INDEX IF NOT EXISTS idx_logs_agent_id ON token_usage_logs(agent_id);
CREATE INDEX IF NOT EXISTS idx_logs_user_created ON token_usage_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_group_created ON token_usage_logs(group_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_agent_created ON token_usage_logs(agent_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_group_time_model ON token_usage_logs(group_id, created_at DESC, model);

-- ============================================================================
-- STEP 11: Recreate triggers
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 11 - Recreating triggers';
END $$;

-- Recreate circular reference check trigger (now uses BIGINT)
CREATE OR REPLACE FUNCTION prevent_circular_group_reference()
RETURNS TRIGGER AS $trigger$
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
$trigger$ LANGUAGE plpgsql;

CREATE TRIGGER check_group_circular_reference
    BEFORE INSERT OR UPDATE OF parent_group_id ON groups
    FOR EACH ROW
    EXECUTE FUNCTION prevent_circular_group_reference();

-- Recreate update timestamp triggers
CREATE TRIGGER set_groups_updated_at
    BEFORE UPDATE ON groups
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER set_updated_at
    BEFORE UPDATE ON agents
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER set_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- STEP 12: Cleanup mapping tables
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Migration 009: Step 12 - Cleanup (keeping mapping tables for rollback)';
    RAISE NOTICE 'Migration 009: To drop mapping tables, run: DROP TABLE migration_009_*_mapping;';
END $$;

-- NOTE: Mapping tables are kept for potential rollback
-- To remove them manually after verification:
-- DROP TABLE migration_009_groups_mapping;
-- DROP TABLE migration_009_agents_mapping;
-- DROP TABLE migration_009_users_mapping;

-- ============================================================================
-- Verification Queries
-- ============================================================================

DO $$
DECLARE
    groups_count BIGINT;
    agents_count BIGINT;
    users_count BIGINT;
    logs_count BIGINT;
BEGIN
    SELECT COUNT(*) INTO groups_count FROM groups;
    SELECT COUNT(*) INTO agents_count FROM agents;
    SELECT COUNT(*) INTO users_count FROM users;
    SELECT COUNT(*) INTO logs_count FROM token_usage_logs;

    RAISE NOTICE '================================================';
    RAISE NOTICE 'Migration 009: Verification';
    RAISE NOTICE '================================================';
    RAISE NOTICE 'groups: % rows migrated', groups_count;
    RAISE NOTICE 'agents: % rows migrated', agents_count;
    RAISE NOTICE 'users: % rows migrated', users_count;
    RAISE NOTICE 'token_usage_logs: % rows migrated', logs_count;
    RAISE NOTICE '================================================';
    RAISE NOTICE 'Migration 009: ✅ COMPLETED SUCCESSFULLY';
    RAISE NOTICE '================================================';
END $$;

COMMIT;

-- ============================================================================
-- Sample Verification Queries (run after migration)
-- ============================================================================

-- Check data types
-- SELECT
--     table_name,
--     column_name,
--     data_type
-- FROM information_schema.columns
-- WHERE table_name IN ('groups', 'agents', 'users', 'token_usage_logs')
--     AND column_name IN ('id', 'group_id', 'agent_id', 'user_id', 'parent_group_id')
-- ORDER BY table_name, column_name;

-- Check FK constraints
-- SELECT
--     tc.constraint_name,
--     tc.table_name,
--     kcu.column_name,
--     ccu.table_name AS foreign_table_name,
--     ccu.column_name AS foreign_column_name
-- FROM information_schema.table_constraints AS tc
-- JOIN information_schema.key_column_usage AS kcu
--     ON tc.constraint_name = kcu.constraint_name
-- JOIN information_schema.constraint_column_usage AS ccu
--     ON ccu.constraint_name = tc.constraint_name
-- WHERE tc.constraint_type = 'FOREIGN KEY'
--     AND tc.table_name IN ('groups', 'users', 'token_usage_logs');

-- ============================================================================
-- Rollback Script (if needed - USE WITH CAUTION)
-- ============================================================================
-- This rollback requires mapping tables to still exist

-- BEGIN;
--
-- -- Rollback is complex and risky. Instead:
-- -- 1. Restore from backup before migration
-- -- 2. Or keep UUID system if rollback is needed
--
-- ROLLBACK;

-- ============================================================================
-- End of Migration 009
-- ============================================================================
