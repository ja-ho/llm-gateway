-- TOBE: LiteLLM Prisma DB Integration Plan
-- ============================================================================
-- Status: NOT IMPLEMENTED (requires PoC testing first)
--
-- Current Workflow (implemented):
--   1. INSERT/UPDATE llm_models (our table)
--   2. PostgreSQL NOTIFY → config/auto_sync_models.py
--   3. python config/build_config_from_db.py
--   4. docker restart llm-gateway-litellm
--   5. LiteLLM reads config.yaml (1-2s downtime)
--
-- Future Workflow (after PoC):
--   1. INSERT/UPDATE llm_models (our table)
--   2. Trigger auto-syncs → LiteLLM_ProxyModelTable
--   3. LiteLLM detects DB change (store_model_in_db: true)
--   4. LiteLLM auto-reloads models (NO RESTART, 0s downtime!)
--
-- ============================================================================

-- PHASE 1: Create LiteLLM Prisma Table
-- ============================================================================

-- LiteLLM Prisma schema (from https://github.com/BerriAI/litellm/blob/main/litellm/proxy/schema.prisma)
CREATE TABLE IF NOT EXISTS "LiteLLM_ProxyModelTable" (
    model_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
    model_name TEXT NOT NULL,
    litellm_params JSONB NOT NULL,
    model_info JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_by TEXT NOT NULL DEFAULT 'sync_trigger',
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'sync_trigger'
);

CREATE INDEX IF NOT EXISTS idx_litellm_proxy_model_name ON "LiteLLM_ProxyModelTable"(model_name);

COMMENT ON TABLE "LiteLLM_ProxyModelTable" IS
    'LiteLLM Prisma table for auto-reload.
     Synced from llm_models via trigger.
     LiteLLM reads this when store_model_in_db: true';

-- PHASE 2: Sync Function (llm_models → LiteLLM_ProxyModelTable)
-- ============================================================================

CREATE OR REPLACE FUNCTION sync_to_litellm_prisma()
RETURNS TRIGGER AS $$
DECLARE
    litellm_params JSONB;
    model_info_json JSONB;
BEGIN
    -- Only sync if is_active = TRUE
    IF NEW.is_active = FALSE THEN
        -- Delete from Prisma table (LiteLLM won't see it)
        DELETE FROM "LiteLLM_ProxyModelTable"
        WHERE model_name = NEW.model_name;

        RETURN NEW;
    END IF;

    -- Build litellm_params JSON
    litellm_params := jsonb_build_object(
        'model', NEW.litellm_model,
        'max_tokens', NEW.max_tokens
    );

    -- Add api_key if required
    IF NEW.api_key_required AND NEW.api_key_env IS NOT NULL THEN
        litellm_params := litellm_params || jsonb_build_object(
            'api_key', 'os.environ/' || NEW.api_key_env
        );
    END IF;

    -- Add api_base if specified
    IF NEW.api_base IS NOT NULL THEN
        litellm_params := litellm_params || jsonb_build_object(
            'api_base', NEW.api_base
        );
    END IF;

    -- Build model_info JSON (preserving our custom fields)
    model_info_json := jsonb_build_object(
        'max_tokens', NEW.max_tokens,
        'max_output_tokens', NEW.max_output_tokens,
        'input_cost_per_token', NEW.input_cost_per_token,
        'output_cost_per_token', NEW.output_cost_per_token,
        'supports_function_calling', NEW.supports_function_calling,
        'supports_vision', NEW.supports_vision,
        'supports_streaming', NEW.supports_streaming,
        -- Our custom fields (preserved in JSON)
        'provider', NEW.provider,
        'description', COALESCE(NEW.description, ''),
        'tags', NEW.tags
    );

    -- Upsert to LiteLLM_ProxyModelTable
    INSERT INTO "LiteLLM_ProxyModelTable" (
        model_name,
        litellm_params,
        model_info,
        created_by,
        updated_by
    ) VALUES (
        NEW.model_name,
        litellm_params,
        model_info_json,
        'sync_trigger',
        'sync_trigger'
    )
    ON CONFLICT (model_name)
    DO UPDATE SET
        litellm_params = EXCLUDED.litellm_params,
        model_info = EXCLUDED.model_info,
        updated_at = CURRENT_TIMESTAMP,
        updated_by = 'sync_trigger';

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION sync_to_litellm_prisma IS
    'Auto-sync llm_models → LiteLLM_ProxyModelTable.
     Transforms flat fields → JSON for LiteLLM Prisma format.
     Triggered on INSERT/UPDATE.';

-- PHASE 3: Create Sync Triggers
-- ============================================================================

-- INSERT/UPDATE trigger
DROP TRIGGER IF EXISTS sync_llm_models_to_prisma ON llm_models;
CREATE TRIGGER sync_llm_models_to_prisma
    AFTER INSERT OR UPDATE ON llm_models
    FOR EACH ROW
    EXECUTE FUNCTION sync_to_litellm_prisma();

-- DELETE trigger
CREATE OR REPLACE FUNCTION sync_delete_to_litellm_prisma()
RETURNS TRIGGER AS $$
BEGIN
    DELETE FROM "LiteLLM_ProxyModelTable"
    WHERE model_name = OLD.model_name;

    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS sync_llm_models_delete_to_prisma ON llm_models;
CREATE TRIGGER sync_llm_models_delete_to_prisma
    AFTER DELETE ON llm_models
    FOR EACH ROW
    EXECUTE FUNCTION sync_delete_to_litellm_prisma();

-- PHASE 4: Initial Sync (one-time, after enabling)
-- ============================================================================

-- Run this to sync all existing active models
DO $$
DECLARE
    model_record RECORD;
BEGIN
    RAISE NOTICE 'Syncing existing models to LiteLLM_ProxyModelTable...';

    FOR model_record IN
        SELECT * FROM llm_models WHERE is_active = TRUE
    LOOP
        -- Trigger will handle the sync
        UPDATE llm_models
        SET updated_at = CURRENT_TIMESTAMP
        WHERE id = model_record.id;

        RAISE NOTICE '  ✓ Synced: %', model_record.model_name;
    END LOOP;

    RAISE NOTICE 'Done!';
END $$;

-- PHASE 5: Required Configuration Changes
-- ============================================================================

-- config/litellm_settings.yaml:
--   general_settings:
--     database_url: os.environ/DATABASE_URL
--     store_model_in_db: true  # <-- Enable this!

-- .env or .env.dev:
--   DATABASE_URL=postgresql://postgres:password@postgres:5432/llm_gateway

-- PHASE 6: Testing Checklist
-- ============================================================================

-- ✅ Step 1: Enable Prisma integration
--   - Apply this migration
--   - Update config/litellm_settings.yaml (set store_model_in_db: true)
--   - Restart LiteLLM

-- ✅ Step 2: Verify sync
--   SELECT COUNT(*) FROM llm_models WHERE is_active = TRUE;
--   SELECT COUNT(*) FROM "LiteLLM_ProxyModelTable";
--   -- Counts should match

-- ✅ Step 3: Test INSERT
--   INSERT INTO llm_models (...)
--   VALUES ('test-model', 'test', 'test/model', ...);
--   -- Check: SELECT * FROM "LiteLLM_ProxyModelTable" WHERE model_name = 'test-model';

-- ✅ Step 4: Test auto-reload (NO RESTART!)
--   -- Make request to new model
--   curl http://localhost:4000/v1/chat/completions \
--     -H "Content-Type: application/json" \
--     -d '{"model": "test-model", "messages": [...]}'
--   -- Should work without restarting LiteLLM!

-- ✅ Step 5: Test is_active toggle
--   UPDATE llm_models SET is_active = FALSE WHERE model_name = 'test-model';
--   -- Check: Model should disappear from LiteLLM_ProxyModelTable
--   -- LiteLLM should return error for this model

-- ✅ Step 6: Test DELETE
--   DELETE FROM llm_models WHERE model_name = 'test-model';
--   -- Check: Model should be removed from LiteLLM_ProxyModelTable

-- PHASE 7: Potential Issues & Solutions
-- ============================================================================

-- Issue 1: LiteLLM requires other Prisma tables (Teams, Users, etc.)
-- Solution:
--   - Test with minimal setup (models only)
--   - If errors occur, create dummy data:
--     INSERT INTO "LiteLLM_OrganizationTable" (org_id, organization_alias)
--     VALUES ('default-org', 'Default Organization');

-- Issue 2: LiteLLM doesn't auto-reload despite store_model_in_db: true
-- Solution:
--   - Check LiteLLM logs: docker logs llm-gateway-litellm
--   - Verify database_url is correct
--   - Check LiteLLM version (>= 1.30.0 recommended)

-- Issue 3: Performance degradation (JSON queries)
-- Solution:
--   - Keep using llm_models for queries (fast, indexed)
--   - Only use LiteLLM_ProxyModelTable for LiteLLM's consumption
--   - Our code always queries llm_models, not Prisma table

-- Issue 4: Sync conflicts or race conditions
-- Solution:
--   - Trigger uses UPSERT (ON CONFLICT)
--   - No race conditions possible (single DB transaction)

-- PHASE 8: Rollback Plan
-- ============================================================================

-- If Prisma integration fails, rollback:
--   1. DROP TRIGGER sync_llm_models_to_prisma ON llm_models;
--   2. DROP TRIGGER sync_llm_models_delete_to_prisma ON llm_models;
--   3. DROP TABLE "LiteLLM_ProxyModelTable";
--   4. config/litellm_settings.yaml: set store_model_in_db: false
--   5. Revert to auto_sync_models.py workflow

-- PHASE 9: Benefits vs Current Approach
-- ============================================================================

-- Current (auto_sync_models.py):
--   ✅ Simple, predictable
--   ✅ No LiteLLM coupling
--   ✅ Easy rollback
--   ❌ 1-2s downtime on restart
--   ❌ Manual script required

-- Future (Prisma sync):
--   ✅ Zero downtime (no restart!)
--   ✅ Instant model availability
--   ✅ Native LiteLLM integration
--   ❌ More complex
--   ❌ LiteLLM version dependency
--   ❌ Potential edge cases

-- ============================================================================
-- Decision: Run PoC first before enabling in production!
-- ============================================================================
