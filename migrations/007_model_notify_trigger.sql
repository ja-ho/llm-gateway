-- ============================================================================
-- Migration 007: Model Change Notification Trigger
-- ============================================================================
-- Purpose: Add PostgreSQL NOTIFY trigger for auto-sync config.yaml rebuild
--
-- Changes:
--   1. Create notification function for llm_models table changes
--   2. Create AFTER trigger on INSERT/UPDATE/DELETE
--   3. Enable real-time config rebuild via auto_sync_models.py listener
--
-- Author: LLM Gateway Team
-- Date: 2026-04-16
-- ============================================================================

-- ============================================================================
-- NOTIFY Function
-- ============================================================================

CREATE OR REPLACE FUNCTION notify_llm_models_changed()
RETURNS TRIGGER AS $$
BEGIN
    -- Send notification with operation type and model details
    PERFORM pg_notify(
        'llm_models_changed',
        json_build_object(
            'operation', TG_OP,
            'model_id', CASE
                WHEN TG_OP = 'DELETE' THEN OLD.id
                ELSE NEW.id
            END,
            'model_name', CASE
                WHEN TG_OP = 'DELETE' THEN OLD.model_name
                ELSE NEW.model_name
            END,
            'timestamp', CURRENT_TIMESTAMP
        )::text
    );

    -- Return appropriate row based on operation
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    ELSE
        RETURN NEW;
    END IF;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- Trigger Definition
-- ============================================================================

-- Drop trigger if exists (for safe re-application)
DROP TRIGGER IF EXISTS llm_models_notify ON llm_models;

-- Create trigger
CREATE TRIGGER llm_models_notify
    AFTER INSERT OR UPDATE OR DELETE ON llm_models
    FOR EACH ROW
    EXECUTE FUNCTION notify_llm_models_changed();

-- ============================================================================
-- Comments
-- ============================================================================

COMMENT ON FUNCTION notify_llm_models_changed() IS
'Sends PostgreSQL NOTIFY on llm_models table changes.
Used by auto_sync_models.py to trigger config.yaml rebuild.

Channel: llm_models_changed
Payload: JSON with operation, model_id, model_name, timestamp

Example:
{
  "operation": "INSERT",
  "model_id": 13,
  "model_name": "gpt-4o",
  "timestamp": "2026-04-16 12:34:56.789"
}';

-- ============================================================================
-- Verification
-- ============================================================================

-- Test the trigger by inserting a test model (commented out)
-- INSERT INTO llm_models (
--     model_name, provider, litellm_model,
--     max_tokens, input_cost_per_token, output_cost_per_token,
--     is_active
-- ) VALUES (
--     '__test_notify__', 'test', 'test/model',
--     1000, 0.0, 0.0,
--     FALSE
-- );

-- Cleanup test model (commented out)
-- DELETE FROM llm_models WHERE model_name = '__test_notify__';

-- ============================================================================
-- End of Migration 007
-- ============================================================================
