-- ============================================================================
-- Migration 006: Budget Threshold Enhancements
-- ============================================================================
-- Purpose: Add global budget warning thresholds and per-policy budget actions
--
-- Changes:
--   1. Global budget thresholds (warning at 80%, critical at 90%)
--   2. Per-policy budget_over_action (BLOCK, AUTO_TRANSFORM, etc.)
--   3. Sample budget-aware transformation chain
--
-- Author: LLM Gateway Team
-- Date: 2026-04-15
-- ============================================================================

-- Add description column if not exists (required for sample policy)
ALTER TABLE usage_policies
  ADD COLUMN IF NOT EXISTS description TEXT;

-- Add global budget warning thresholds
ALTER TABLE global_config
  ADD COLUMN IF NOT EXISTS budget_warning_threshold_1 INT DEFAULT 80
    CHECK (budget_warning_threshold_1 >= 0 AND budget_warning_threshold_1 <= 100);

ALTER TABLE global_config
  ADD COLUMN IF NOT EXISTS budget_warning_threshold_2 INT DEFAULT 90
    CHECK (budget_warning_threshold_2 >= 0 AND budget_warning_threshold_2 <= 100);

-- Add budget-specific action to usage policies
ALTER TABLE usage_policies
  ADD COLUMN IF NOT EXISTS budget_over_action VARCHAR(30) DEFAULT 'INHERIT_COST'
    CHECK (budget_over_action IN (
      'BLOCK',                -- Hard block all requests
      'BLOCK_WITH_SUGGESTION', -- Block with free model suggestions
      'AUTO_TRANSFORM',        -- Automatically transform to cheaper model
      'FALLBACK_FREE',         -- Fallback to free models only
      'RPM_THROTTLE',          -- Apply RPM throttling
      'INHERIT_COST'           -- Use cost_over_limit_action
    ));

-- Initialize global thresholds if not already set
UPDATE global_config
SET
  budget_warning_threshold_1 = COALESCE(budget_warning_threshold_1, 80),
  budget_warning_threshold_2 = COALESCE(budget_warning_threshold_2, 90)
WHERE budget_warning_threshold_1 IS NULL OR budget_warning_threshold_2 IS NULL;

-- Create sample budget-aware policy
INSERT INTO usage_policies (
  policy_name,
  description,
  use_daily_limit,
  daily_token_limit,
  use_monthly_limit,
  monthly_token_limit,
  use_daily_cost_limit,
  daily_cost_limit,
  use_monthly_cost_limit,
  monthly_cost_limit,
  cost_over_limit_action,
  budget_over_action,
  transformation_chain,
  created_at,
  updated_at
) VALUES (
  'cost_aware_engineering',
  'Budget-aware policy with progressive model transformation',
  TRUE,
  1000000,
  TRUE,
  30000000,
  TRUE,
  50.0,
  TRUE,
  1000.0,
  'FALLBACK_FREE',
  'AUTO_TRANSFORM',
  '[
    {"model": "claude-opus-4", "budget_threshold_pct": 50},
    {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
    {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
    {"model": "llama3.1-70b"}
  ]'::jsonb,
  NOW(),
  NOW()
) ON CONFLICT (policy_name) DO UPDATE SET
  budget_over_action = EXCLUDED.budget_over_action,
  transformation_chain = EXCLUDED.transformation_chain,
  updated_at = NOW();

-- Add comment explaining budget_threshold_pct in transformation_chain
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

-- ============================================================================
-- End of Migration 006
-- ============================================================================
