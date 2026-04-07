# Database Migrations

This directory contains SQL migration scripts for the LLM Gateway database schema.

## Applying Migrations

### Migration 002: Team Roles and Permissions

This migration adds team management features including:
- User roles (user, team_admin, sys_admin)
- Team-based API permissions (allowed_models, allowed_routes)
- Team usage tracking views
- Sample teams and users with different roles

**To apply:**

```bash
# Set environment variables
export POSTGRES_HOST="your-postgres-host"
export POSTGRES_USER="postgres"
export POSTGRES_DB="llm_gateway"

# Apply migration
psql -h $POSTGRES_HOST -U $POSTGRES_USER -d $POSTGRES_DB -f migrations/002_add_team_roles_and_permissions.sql
```

**Or using Docker:**

```bash
docker exec -i your-postgres-container psql -U postgres -d llm_gateway < migrations/002_add_team_roles_and_permissions.sql
```

## Migration Safety

All migrations use `IF NOT EXISTS` and `DO $$` blocks to ensure:
- Idempotent execution (safe to run multiple times)
- No data loss if columns/tables already exist
- Graceful handling of existing data

## Rollback

To rollback migration 002:

```sql
-- Remove added columns
ALTER TABLE users DROP COLUMN IF EXISTS role;
ALTER TABLE users DROP COLUMN IF EXISTS email;
ALTER TABLE users DROP COLUMN IF EXISTS name;

ALTER TABLE teams DROP COLUMN IF EXISTS allowed_models;
ALTER TABLE teams DROP COLUMN IF EXISTS allowed_routes;
ALTER TABLE teams DROP COLUMN IF EXISTS description;
ALTER TABLE teams DROP COLUMN IF EXISTS is_active;

-- Drop added views
DROP VIEW IF EXISTS daily_usage_by_team;
DROP VIEW IF EXISTS team_policies;
DROP VIEW IF EXISTS user_roles_overview;

-- Note: Sample data will remain unless manually deleted
```

## Verification

After applying the migration, verify with:

```sql
-- Check new columns exist
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_name = 'users' AND column_name IN ('role', 'email', 'name');

-- Check team permissions columns
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_name = 'teams' AND column_name IN ('allowed_models', 'allowed_routes');

-- View sample teams
SELECT * FROM teams;

-- View user roles
SELECT id, username, email, role, team_id FROM users;
```
