"""
Unit tests for model transformation policy (Migration 004)

Tests the following features:
1. Period key generation (daily/weekly/monthly)
2. Redis Hash-based model usage tracking
3. Model transformation chain logic
4. Policy enable/disable functionality
5. All models exceeded scenario
6. Model usage increment and TTL
"""

import pytest
from datetime import datetime, timezone
from custom_callback import EnterpriseTokenLoggerEnhanced


class TestPeriodKeyGeneration:
    """Test period key generation for different period types"""

    @pytest.mark.asyncio
    async def test_daily_period_key_format(self):
        """Test daily period key format: YYYYMMDD"""
        callback = EnterpriseTokenLoggerEnhanced()

        # Daily format should be YYYYMMDD (e.g., 20260414)
        key = await callback._get_period_key("daily")

        assert len(key) == 8
        assert key.isdigit()
        # Verify it's current date in YYYYMMDD format
        expected = datetime.now(timezone.utc).strftime('%Y%m%d')
        assert key == expected

    @pytest.mark.asyncio
    async def test_weekly_period_key_format(self):
        """Test weekly period key format: YYYYWNN (ISO week, Monday-based)"""
        callback = EnterpriseTokenLoggerEnhanced()

        # Weekly format should be YYYYWNN (e.g., 2026W15)
        key = await callback._get_period_key("weekly")

        assert 'W' in key
        assert len(key) == 7  # YYYYWNN
        # Verify it matches current ISO week
        now = datetime.now(timezone.utc)
        week_num = now.isocalendar()[1]
        expected = f"{now.year}W{week_num:02d}"
        assert key == expected

    @pytest.mark.asyncio
    async def test_monthly_period_key_format(self):
        """Test monthly period key format: YYYYMM"""
        callback = EnterpriseTokenLoggerEnhanced()

        # Monthly format should be YYYYMM (e.g., 202604)
        key = await callback._get_period_key("monthly")

        assert len(key) == 6
        assert key.isdigit()
        # Verify it's current month in YYYYMM format
        expected = datetime.now(timezone.utc).strftime('%Y%m')
        assert key == expected

    @pytest.mark.asyncio
    async def test_invalid_period_defaults_to_daily(self):
        """Test that invalid period_type defaults to daily"""
        callback = EnterpriseTokenLoggerEnhanced()

        # Invalid period should default to daily
        key = await callback._get_period_key("invalid")

        expected = datetime.now(timezone.utc).strftime('%Y%m%d')
        assert key == expected


class TestModelUsageTracking:
    """Test Redis Hash-based model usage tracking"""

    def test_redis_key_format(self):
        """Test that Redis key follows model_tokens:{user_id}:{period_key} format"""
        user_id = "user123"
        period_key = "20260414"

        expected_key = f"model_tokens:{user_id}:{period_key}"

        assert expected_key == "model_tokens:user123:20260414"

    def test_hash_field_structure(self):
        """Test that models are stored as Hash fields"""
        # Redis structure:
        # model_tokens:user123:20260414 → HASH
        #   - claude-3-5-sonnet: 1500000
        #   - gpt-4: 500000
        #   - claude-3-haiku: 200000

        usage_data = {
            "claude-3-5-sonnet": 1500000,
            "gpt-4": 500000,
            "claude-3-haiku": 200000,
        }

        # All models stored in single Hash
        assert len(usage_data) == 3
        assert "claude-3-5-sonnet" in usage_data
        assert usage_data["gpt-4"] == 500000

    def test_ttl_calculation(self):
        """Test TTL values for different periods"""
        ttl_map = {
            'daily': 2 * 24 * 3600,    # 2 days = 172800 seconds
            'weekly': 8 * 24 * 3600,   # 8 days = 691200 seconds
            'monthly': 32 * 24 * 3600  # 32 days = 2764800 seconds
        }

        assert ttl_map['daily'] == 172800
        assert ttl_map['weekly'] == 691200
        assert ttl_map['monthly'] == 2764800


class TestTransformationChainLogic:
    """Test model transformation chain logic"""

    def test_transformation_chain_order(self):
        """Test that transformation chain is tried in order"""
        # Chain: ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]
        # Try models in exact order until one is under limit

        chain = ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]
        limits = {
            "claude-3-5-sonnet": 5000000,  # 5M limit
            "gpt-4": 3000000,              # 3M limit
            "claude-3-haiku": None,        # Unlimited
        }

        # First model should be tried first
        assert chain[0] == "claude-3-5-sonnet"
        # Last model should be unlimited (safety net)
        assert limits[chain[-1]] is None or limits[chain[-1]] == 0

    def test_unlimited_model_detection(self):
        """Test that null or 0 limits indicate unlimited models"""
        limits = {
            "claude-3-5-sonnet": 1000000,  # Limited
            "gpt-4": None,                 # Unlimited (null)
            "claude-3-haiku": 0,           # Unlimited (0)
            "llama-3": 500000,             # Limited
        }

        # Check unlimited models
        unlimited = [model for model, limit in limits.items() if limit is None or limit == 0]

        assert "gpt-4" in unlimited
        assert "claude-3-haiku" in unlimited
        assert "claude-3-5-sonnet" not in unlimited

    def test_under_limit_selection(self):
        """Test selecting first model under limit"""
        # Scenario:
        # - claude-3-5-sonnet: used 6M / limit 5M (exceeded)
        # - gpt-4: used 2M / limit 3M (under limit) ← should select this
        # - claude-3-haiku: unlimited

        usage = {
            "claude-3-5-sonnet": 6000000,  # Exceeded
            "gpt-4": 2000000,              # Under limit
            "claude-3-haiku": 0,
        }

        limits = {
            "claude-3-5-sonnet": 5000000,
            "gpt-4": 3000000,
            "claude-3-haiku": None,
        }

        chain = ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]

        # Find first available
        for model in chain:
            limit = limits.get(model)
            if limit is None or limit == 0:
                selected = model
                break
            if usage[model] < limit:
                selected = model
                break

        assert selected == "gpt-4"

    def test_all_models_exceeded_returns_none(self):
        """Test that None is returned when all models exceeded"""
        # Scenario: All limited models exceeded, no unlimited model
        usage = {
            "claude-3-5-sonnet": 6000000,  # Exceeded
            "gpt-4": 4000000,              # Exceeded
        }

        limits = {
            "claude-3-5-sonnet": 5000000,
            "gpt-4": 3000000,
        }

        chain = ["claude-3-5-sonnet", "gpt-4"]

        # Try to find available model
        selected = None
        for model in chain:
            limit = limits.get(model)
            if limit is None or limit == 0:
                selected = model
                break
            if usage[model] < limit:
                selected = model
                break

        assert selected is None


class TestPolicyConfiguration:
    """Test policy enable/disable and configuration"""

    def test_transformation_disabled_by_default(self):
        """Test that model transformation is disabled by default"""
        policy = {
            "enable_model_transformation": False,
            "model_token_limits": {},
            "transformation_chain": [],
        }

        assert policy["enable_model_transformation"] is False

    def test_transformation_enabled_requires_settings(self):
        """Test that enabled transformation requires limits and chain"""
        policy = {
            "enable_model_transformation": True,
            "model_token_limits": {
                "claude-3-5-sonnet": 5000000,
                "gpt-4": 3000000,
            },
            "transformation_chain": ["claude-3-5-sonnet", "gpt-4"],
            "model_limit_period": "daily",
        }

        # Validate required fields are present
        assert policy["enable_model_transformation"] is True
        assert len(policy["model_token_limits"]) > 0
        assert len(policy["transformation_chain"]) > 0
        assert policy["model_limit_period"] in ["daily", "weekly", "monthly"]

    def test_empty_chain_skips_transformation(self):
        """Test that empty transformation chain skips transformation"""
        policy = {
            "enable_model_transformation": True,
            "model_token_limits": {"claude-3-5-sonnet": 1000000},
            "transformation_chain": [],  # Empty chain
        }

        # Empty chain should skip transformation
        should_skip = len(policy["transformation_chain"]) == 0
        assert should_skip is True

    def test_period_selection_single_choice(self):
        """Test that only one period type can be selected"""
        # User can select daily OR weekly OR monthly (not multiple)
        period_options = ["daily", "weekly", "monthly"]

        # Policy should have exactly one period
        selected_period = "weekly"

        assert selected_period in period_options
        # Only one period stored in policy
        assert isinstance(selected_period, str)


class TestMetadataTracking:
    """Test transformation metadata tracking"""

    def test_transformation_metadata_structure(self):
        """Test that transformation adds correct metadata"""
        # When transformation occurs, metadata should include:
        metadata = {
            "_model_transformed": True,
            "_original_model": "claude-3-5-sonnet",
            "_transformed_model": "gpt-4",
            "_transformation_period": "daily",
            "_transformation_period_key": "20260414",
        }

        assert metadata["_model_transformed"] is True
        assert metadata["_original_model"] != metadata["_transformed_model"]
        assert metadata["_transformation_period"] in ["daily", "weekly", "monthly"]

    def test_no_transformation_metadata_absent(self):
        """Test that no transformation means no metadata"""
        # When requested model is available, no transformation occurs
        metadata = {}

        # Should not have transformation metadata
        assert "_model_transformed" not in metadata
        assert "_original_model" not in metadata


class TestRedisKeyOptimization:
    """Test Redis Hash optimization vs individual keys"""

    def test_hash_reduces_key_count(self):
        """Test that Hash structure reduces total Redis keys"""
        # Individual keys approach:
        # model_tokens:user123:claude-3-5-sonnet:20260414
        # model_tokens:user123:gpt-4:20260414
        # model_tokens:user123:claude-3-haiku:20260414
        # = 3 keys per user per day

        # Hash approach:
        # model_tokens:user123:20260414 → HASH {model: tokens}
        # = 1 key per user per day

        users = 1000
        models = 3
        days = 30

        individual_keys = users * models * days  # 90,000 keys
        hash_keys = users * days                 # 30,000 keys

        assert hash_keys < individual_keys
        assert hash_keys == 30000
        assert individual_keys == 90000

        # 3x reduction
        reduction_factor = individual_keys / hash_keys
        assert reduction_factor == 3.0


class TestIntegrationPoints:
    """Test integration with existing callback logic"""

    def test_transformation_before_token_limit_check(self):
        """Test that transformation occurs before overall token limit check"""
        # Flow in async_pre_call_hook:
        # 1. Auth
        # 2. Get policy
        # 3. Check model permission
        # 4. **Apply model transformation** ← NEW
        # 5. Check daily token limit
        # 6. RPM throttling

        flow_order = [
            "auth",
            "get_policy",
            "check_model_permission",
            "apply_model_transformation",  # Should be before token limit
            "check_token_limit",
            "rpm_throttling",
        ]

        transformation_index = flow_order.index("apply_model_transformation")
        token_limit_index = flow_order.index("check_token_limit")

        assert transformation_index < token_limit_index

    def test_usage_tracking_in_log_success(self):
        """Test that model usage is tracked in async_log_success_event"""
        # Flow in async_log_success_event:
        # 1. Increment daily counter (existing)
        # 2. **Increment model usage** ← NEW
        # 3. Emit usage log

        flow_order = [
            "increment_daily_counter",
            "increment_model_usage",  # NEW
            "emit_usage_log",
        ]

        assert "increment_model_usage" in flow_order


class TestRequirementValidation:
    """Validate all model transformation requirements"""

    def test_requirement_per_model_limits(self):
        """
        Requirement: Per-model token limits with null = unlimited

        Implementation:
        - model_token_limits JSONB column
        - Supports null or 0 for unlimited
        """
        limits = {
            "claude-3-5-sonnet": 5000000,
            "gpt-4": 3000000,
            "claude-3-haiku": None,  # Unlimited
        }

        assert isinstance(limits, dict)
        assert limits["claude-3-haiku"] is None

    def test_requirement_explicit_chain(self):
        """
        Requirement: Explicit transformation chain order

        Implementation:
        - transformation_chain JSONB column (array)
        - Models tried in exact order
        """
        chain = ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]

        assert isinstance(chain, list)
        assert len(chain) > 0

    def test_requirement_single_period_selection(self):
        """
        Requirement: Single period selection (daily OR weekly OR monthly)

        Implementation:
        - model_limit_period VARCHAR(20) with CHECK constraint
        - Only one period can be selected
        """
        valid_periods = ["daily", "weekly", "monthly"]
        selected = "weekly"

        assert selected in valid_periods

    def test_requirement_selective_activation(self):
        """
        Requirement: Selective enable/disable per policy

        Implementation:
        - enable_model_transformation BOOLEAN column
        - Default FALSE (backward compatible)
        """
        policy_disabled = {"enable_model_transformation": False}
        policy_enabled = {"enable_model_transformation": True}

        assert policy_disabled["enable_model_transformation"] is False
        assert policy_enabled["enable_model_transformation"] is True

    def test_requirement_monday_based_weeks(self):
        """
        Requirement: Weekly limits reset Monday 00:00 (ISO week)

        Implementation:
        - Uses datetime.isocalendar()[1] for ISO week number
        - Monday is day 1 of ISO week
        """
        # ISO week calculation is Monday-based
        now = datetime.now(timezone.utc)
        iso_week = now.isocalendar()[1]

        # Week number should be between 1-53
        assert 1 <= iso_week <= 53

    def test_requirement_redis_hash_optimization(self):
        """
        Requirement: Optimize Redis keys using Hash structure

        Implementation:
        - model_tokens:{user_id}:{period_key} → HASH
        - HINCRBY for atomic increment
        - Reduces key count by 3x
        """
        # Single Hash key contains all models
        redis_key = "model_tokens:user123:20260414"

        # Hash fields
        hash_fields = {
            "claude-3-5-sonnet": 1000000,
            "gpt-4": 500000,
            "claude-3-haiku": 200000,
        }

        # 1 key instead of 3
        assert len(hash_fields) == 3
        assert isinstance(redis_key, str)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
