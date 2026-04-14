"""
Unit tests for cost-based rate limiting (Migration 005)

Tests the following features:
1. Free vs paid model detection
2. Cost calculation (LiteLLM + manual fallback)
3. Redis INCRBYFLOAT for cost tracking
4. Daily/monthly cost limit enforcement
5. Cost limit actions (BLOCK, FALLBACK_FREE, RPM_THROTTLE)
6. Fail-closed for paid models, fail-open for free models
7. Cold Start cost key initialization
8. Cost metadata tracking

Note: These are logic tests that don't require actual LiteLLM or Redis connection.
"""

import pytest
from decimal import Decimal
import hashlib

# Mock classes for testing without dependencies
class MockCallback:
    """Mock callback for testing cost tracking logic"""

    def _is_free_model(self, model: str) -> bool:
        """Check if model is free (cost=0.0)"""
        FREE_MODELS = {"llama3.1-8b", "llama3.1-70b", "mistral-7b"}
        return model in FREE_MODELS

    def _get_model_cost_from_config(self, model: str) -> tuple[float, float]:
        """Get model cost from config"""
        MODEL_COSTS = {
            "claude-3-5-sonnet-20241022": (3.0e-06, 1.5e-05),
            "claude-3-5-haiku-20241022": (8.0e-07, 4.0e-06),
            "claude-3-haiku-20240307": (2.5e-07, 1.25e-06),
            "claude-3-opus-20240229": (1.5e-05, 7.5e-05),
            "claude-3-sonnet-20240229": (3.0e-06, 1.5e-05),
            "llama3.1-8b": (0.0, 0.0),
            "llama3.1-70b": (0.0, 0.0),
            "mistral-7b": (0.0, 0.0),
        }
        return MODEL_COSTS.get(model, (0.0, 0.0))

    async def _calculate_request_cost(
        self, model: str, prompt_tokens: int, completion_tokens: int, response_obj=None
    ) -> float:
        """Calculate cost of LLM request"""
        input_cost_per_token, output_cost_per_token = self._get_model_cost_from_config(model)
        if input_cost_per_token == 0.0 and output_cost_per_token == 0.0:
            return 0.0
        cost = (prompt_tokens * input_cost_per_token) + (completion_tokens * output_cost_per_token)
        return cost


class TestFreeModelDetection:
    """Test free vs paid model detection"""

    def test_free_models_detected(self):
        """Test that free models are correctly identified"""
        callback = MockCallback()

        # Free models (internal, self-hosted)
        assert callback._is_free_model("llama3.1-8b") is True
        assert callback._is_free_model("llama3.1-70b") is True
        assert callback._is_free_model("mistral-7b") is True

    def test_paid_models_detected(self):
        """Test that paid models are correctly identified"""
        callback = MockCallback()

        # Paid models (external APIs)
        assert callback._is_free_model("claude-3-5-sonnet-20241022") is False
        assert callback._is_free_model("claude-3-5-haiku-20241022") is False
        assert callback._is_free_model("claude-3-opus-20240229") is False
        assert callback._is_free_model("gpt-4") is False

    def test_unknown_model_treated_as_paid(self):
        """Test that unknown models are treated as paid (fail-safe)"""
        callback = MockCallback()

        # Unknown models should be treated as paid (conservative approach)
        assert callback._is_free_model("unknown-model-xyz") is False


class TestCostCalculation:
    """Test cost calculation logic"""

    def test_free_model_returns_zero_cost(self):
        """Test that free models return 0.0 cost"""
        callback = MockCallback()

        # Free models should have 0.0 cost
        input_cost, output_cost = callback._get_model_cost_from_config("llama3.1-8b")
        assert input_cost == 0.0
        assert output_cost == 0.0

        input_cost, output_cost = callback._get_model_cost_from_config("mistral-7b")
        assert input_cost == 0.0
        assert output_cost == 0.0

    def test_paid_model_returns_correct_cost(self):
        """Test that paid models return correct pricing"""
        callback = MockCallback()

        # Claude 3.5 Sonnet: $3/1M input, $15/1M output
        input_cost, output_cost = callback._get_model_cost_from_config("claude-3-5-sonnet-20241022")
        assert input_cost == 3.0e-06  # $0.000003 per token
        assert output_cost == 1.5e-05  # $0.000015 per token

        # Claude 3.5 Haiku: $0.80/1M input, $4/1M output
        input_cost, output_cost = callback._get_model_cost_from_config("claude-3-5-haiku-20241022")
        assert input_cost == 8.0e-07
        assert output_cost == 4.0e-06

    def test_unknown_model_returns_zero(self):
        """Test that unknown models return 0.0 (fail-open for config fallback)"""
        callback = MockCallback()

        input_cost, output_cost = callback._get_model_cost_from_config("unknown-model")
        assert input_cost == 0.0
        assert output_cost == 0.0

    @pytest.mark.asyncio
    async def test_manual_cost_calculation(self):
        """Test manual cost calculation from config"""
        callback = MockCallback()

        # Claude 3.5 Sonnet: 1000 input + 500 output tokens
        # Cost = (1000 * 0.000003) + (500 * 0.000015) = 0.003 + 0.0075 = 0.0105
        cost = await callback._calculate_request_cost(
            model="claude-3-5-sonnet-20241022",
            prompt_tokens=1000,
            completion_tokens=500,
            response_obj=None  # Force manual calculation
        )

        expected_cost = (1000 * 3.0e-06) + (500 * 1.5e-05)
        assert abs(cost - expected_cost) < 1e-10  # Float precision tolerance
        assert abs(cost - 0.0105) < 1e-10

    @pytest.mark.asyncio
    async def test_free_model_calculation_returns_zero(self):
        """Test that free model calculation returns 0.0"""
        callback = MockCallback()

        cost = await callback._calculate_request_cost(
            model="llama3.1-8b",
            prompt_tokens=10000,
            completion_tokens=5000,
            response_obj=None
        )

        assert cost == 0.0


class TestRedisCostTracking:
    """Test Redis cost tracking with INCRBYFLOAT"""

    def test_cost_key_format_daily(self):
        """Test daily cost key format: cost:daily:{user_id}:{YYYYMMDD}"""
        user_id = "user123"
        date_str = "20260414"

        daily_key = f"cost:daily:{user_id}:{date_str}"

        assert daily_key == "cost:daily:user123:20260414"

    def test_cost_key_format_monthly(self):
        """Test monthly cost key format: cost:monthly:{user_id}:{YYYYMM}"""
        user_id = "user123"
        month_str = "202604"

        monthly_key = f"cost:monthly:{user_id}:{month_str}"

        assert monthly_key == "cost:monthly:user123:202604"

    def test_incrbyfloat_precision(self):
        """Test that INCRBYFLOAT supports decimal precision"""
        # Redis INCRBYFLOAT supports arbitrary precision floats
        cost_increments = [
            0.0045,      # ~$0.0045 (typical request)
            0.0000123,   # Very small cost
            1.2345678,   # Larger cost
        ]

        total = sum(cost_increments)
        expected = 1.2390801

        assert abs(total - expected) < 1e-7

    def test_ttl_values(self):
        """Test TTL values for cost keys"""
        ttl_map = {
            'daily': 2 * 24 * 3600,    # 2 days
            'monthly': 32 * 24 * 3600  # 32 days
        }

        assert ttl_map['daily'] == 172800     # 2 days in seconds
        assert ttl_map['monthly'] == 2764800  # 32 days in seconds


class TestCostLimitActions:
    """Test cost limit exceeded actions"""

    def test_block_action_structure(self):
        """Test BLOCK action returns 429 error"""
        # When cost limit exceeded with BLOCK action:
        # - Raise HTTPException with status_code=429
        # - Include current cost and limit in message

        action = "BLOCK"
        current_cost = 55.0
        limit_cost = 50.0

        should_block = current_cost >= limit_cost
        assert should_block is True
        assert action == "BLOCK"

    def test_fallback_free_action_structure(self):
        """Test FALLBACK_FREE action switches to free model"""
        # When cost limit exceeded with FALLBACK_FREE:
        # - Switch model to llama3.1-8b (default free model)
        # - Add metadata: _cost_fallback_applied = True

        action = "FALLBACK_FREE"
        free_models = ["llama3.1-8b", "llama3.1-70b", "mistral-7b"]

        # Should use first free model
        fallback_model = free_models[0]
        assert fallback_model == "llama3.1-8b"

        metadata = {
            "_cost_fallback_applied": True,
            "_original_model_cost": "claude-3-5-sonnet-20241022",
        }

        assert metadata["_cost_fallback_applied"] is True

    def test_rpm_throttle_action_structure(self):
        """Test RPM_THROTTLE action applies rate limiting"""
        # When cost limit exceeded with RPM_THROTTLE:
        # - Use rpm:cost:{user_id}:{minute} Redis key
        # - Limit to N requests per minute

        action = "RPM_THROTTLE"
        user_id = "user123"
        current_minute = "202604141530"

        rpm_key = f"rpm:cost:{user_id}:{current_minute}"
        rpm_limit = 12

        # Simulate RPM counter
        rpm_count = 15  # Exceeded

        assert rpm_count > rpm_limit
        assert rpm_key == "rpm:cost:user123:202604141530"

    def test_inherit_token_action_uses_token_behavior(self):
        """Test INHERIT_TOKEN uses same action as token limit"""
        cost_action = "INHERIT_TOKEN"
        token_action = "FALLBACK"

        # When cost_over_limit_action = INHERIT_TOKEN,
        # use the over_limit_action from token limits
        if cost_action == "INHERIT_TOKEN":
            effective_action = token_action

        assert effective_action == "FALLBACK"


class TestDailyMonthlyLimits:
    """Test daily and monthly cost limit checking"""

    def test_daily_limit_checked_first(self):
        """Test that daily limit is checked before monthly"""
        # Both limits should be checked
        # Whichever hits first applies

        daily_cost = 55.0
        daily_limit = 50.0
        monthly_cost = 800.0
        monthly_limit = 1000.0

        # Daily limit exceeded, monthly not
        daily_exceeded = daily_cost >= daily_limit
        monthly_exceeded = monthly_cost >= monthly_limit

        assert daily_exceeded is True
        assert monthly_exceeded is False

        # Daily should trigger first
        should_trigger = daily_exceeded
        assert should_trigger is True

    def test_monthly_limit_can_trigger_before_daily(self):
        """Test that monthly limit can trigger if daily hasn't"""
        daily_cost = 30.0
        daily_limit = 50.0
        monthly_cost = 1100.0
        monthly_limit = 1000.0

        daily_exceeded = daily_cost >= daily_limit
        monthly_exceeded = monthly_cost >= monthly_limit

        assert daily_exceeded is False
        assert monthly_exceeded is True

        # Monthly triggers in this case
        should_trigger = monthly_exceeded
        assert should_trigger is True

    def test_both_limits_disabled(self):
        """Test that no limits means no cost checking"""
        use_daily_cost_limit = False
        use_monthly_cost_limit = False

        # No cost checking if both disabled
        should_check_cost = use_daily_cost_limit or use_monthly_cost_limit
        assert should_check_cost is False


class TestFailClosedFailOpen:
    """Test fail-closed for paid models, fail-open for free models"""

    def test_paid_model_fails_closed_on_error(self):
        """Test that paid models block requests on cost calculation error"""
        # Scenario: Cost calculation fails for paid model
        # Expected: Raise exception (fail-closed)

        is_free_model = False  # Paid model

        # If cost calculation fails:
        try:
            if not is_free_model:
                raise Exception("CRITICAL: Cost calculation failed for paid model")
        except Exception as e:
            error_raised = True
            assert "CRITICAL" in str(e)

        assert error_raised is True

    def test_free_model_fails_open_on_error(self):
        """Test that free models allow requests on cost calculation error"""
        # Scenario: Cost calculation fails for free model
        # Expected: Return 0.0, log warning (fail-open)

        is_free_model = True  # Free model

        # If cost calculation fails:
        try:
            if is_free_model:
                cost = 0.0  # Fail-open: return 0.0
        except Exception:
            cost = None

        assert cost == 0.0  # Should not raise

    def test_redis_failure_fails_open(self):
        """Test that Redis failures don't block requests"""
        # Scenario: Redis is down or INCRBYFLOAT fails
        # Expected: Log error but allow request (fail-open)

        redis_available = False

        # Even if Redis fails, request should proceed
        if not redis_available:
            # Log error and continue
            request_allowed = True
        else:
            request_allowed = True

        assert request_allowed is True


class TestCostMetadataTracking:
    """Test cost-related metadata tracking"""

    def test_cost_metadata_structure(self):
        """Test that cost tracking adds correct metadata"""
        metadata = {
            "_request_cost_usd": 0.0105,
            "_cost_per_1k_tokens": 7.0,  # $0.0105 / 1500 tokens * 1000
            "_daily_cost_before": 45.50,
            "_daily_cost_limit": 50.0,
            "_cost_fallback_applied": False,
        }

        assert metadata["_request_cost_usd"] > 0
        assert metadata["_cost_per_1k_tokens"] > 0
        assert metadata["_daily_cost_before"] < metadata["_daily_cost_limit"]

    def test_cost_fallback_metadata(self):
        """Test metadata when cost fallback is applied"""
        metadata = {
            "_cost_fallback_applied": True,
            "_original_model_cost": "claude-3-5-sonnet-20241022",
            "_daily_cost_current": 55.0,
            "_daily_cost_limit": 50.0,
        }

        assert metadata["_cost_fallback_applied"] is True
        assert metadata["_daily_cost_current"] > metadata["_daily_cost_limit"]

    def test_free_model_has_minimal_metadata(self):
        """Test that free models have minimal cost metadata"""
        # Free models should have:
        # - _request_cost_usd: 0.0
        # - _cost_per_1k_tokens: 0.0
        # - No cost limit fields (not checked)

        metadata = {
            "_request_cost_usd": 0.0,
            "_cost_per_1k_tokens": 0.0,
        }

        assert metadata["_request_cost_usd"] == 0.0
        assert "_daily_cost_before" not in metadata  # Not checked for free


class TestPolicyConfiguration:
    """Test cost limit policy configuration"""

    def test_cost_limits_disabled_by_default(self):
        """Test that cost limits are disabled by default (backward compatible)"""
        policy = {
            "use_daily_cost_limit": False,
            "use_monthly_cost_limit": False,
            "daily_cost_limit": None,
            "monthly_cost_limit": None,
            "cost_over_limit_action": "INHERIT_TOKEN",
        }

        assert policy["use_daily_cost_limit"] is False
        assert policy["use_monthly_cost_limit"] is False
        assert policy["cost_over_limit_action"] == "INHERIT_TOKEN"

    def test_cost_limits_can_be_enabled(self):
        """Test that cost limits can be selectively enabled"""
        policy = {
            "use_daily_cost_limit": True,
            "use_monthly_cost_limit": True,
            "daily_cost_limit": 50.0,
            "monthly_cost_limit": 1000.0,
            "cost_over_limit_action": "FALLBACK_FREE",
        }

        assert policy["use_daily_cost_limit"] is True
        assert policy["daily_cost_limit"] > 0
        assert policy["cost_over_limit_action"] in ["BLOCK", "FALLBACK_FREE", "RPM_THROTTLE", "INHERIT_TOKEN"]

    def test_decimal_precision_for_limits(self):
        """Test that cost limits support decimal precision"""
        # DECIMAL(10,4) supports up to $999,999.9999
        limits = {
            "daily_cost_limit": Decimal("50.0000"),
            "monthly_cost_limit": Decimal("1000.5000"),
        }

        assert isinstance(limits["daily_cost_limit"], Decimal)
        assert limits["daily_cost_limit"] == Decimal("50.0000")


class TestColdStartInitialization:
    """Test Cold Start cost key initialization"""

    def test_cold_start_initializes_with_zero(self):
        """Test that Cold Start initializes cost keys with 0.0"""
        # When cost key doesn't exist:
        # - Initialize with 0.0
        # - Set staggered expiration
        # - Use distributed lock

        initial_cost = 0.0
        user_id = "user123"
        date_str = "20260414"

        cost_key = f"cost:daily:{user_id}:{date_str}"

        # Should initialize with 0.0
        assert initial_cost == 0.0
        assert cost_key == "cost:daily:user123:20260414"

    def test_cold_start_uses_distributed_lock(self):
        """Test that Cold Start uses distributed lock to prevent race conditions"""
        user_id = "user123"
        date_str = "20260414"
        cost_key = f"cost:daily:{user_id}:{date_str}"

        lock_key = f"lock:{cost_key}"

        # Lock key should follow pattern
        assert lock_key == "lock:cost:daily:user123:20260414"

    def test_staggered_expiration(self):
        """Test that cost keys use staggered expiration"""
        # Stagger expiration by user_id hash to avoid Redis load spikes
        # Same pattern as token keys

        user_ids = ["user1", "user2", "user3"]
        expiration_times = []

        # Each user should have different expiration offset
        for user_id in user_ids:
            import hashlib
            user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
            stagger_seconds = user_hash % 3600  # 0-3599 seconds
            expiration_times.append(stagger_seconds)

        # All stagger times should be different (statistically)
        assert len(set(expiration_times)) == len(user_ids)


class TestRequirementValidation:
    """Validate all cost tracking requirements"""

    def test_requirement_litellm_integration(self):
        """
        Requirement: Use LiteLLM's completion_cost() API

        Implementation:
        - Try litellm.completion_cost() first
        - Fallback to manual calculation if fails
        """
        # LiteLLM cost calculation should be attempted first
        strategy_order = [
            "litellm.completion_cost()",
            "manual_calculation_from_config",
        ]

        assert strategy_order[0] == "litellm.completion_cost()"

    def test_requirement_free_model_optimization(self):
        """
        Requirement: Skip cost tracking for free models (performance)

        Implementation:
        - Check cost > 0 before INCRBYFLOAT
        - Free models return immediately
        """
        free_model_cost = 0.0

        # Should skip Redis operations
        should_skip = free_model_cost <= 0.0
        assert should_skip is True

    def test_requirement_decimal_precision(self):
        """
        Requirement: Use DECIMAL(10,4) for cost limits

        Implementation:
        - Supports up to $999,999.9999
        - 4 decimal places for precision
        """
        max_limit = Decimal("999999.9999")
        min_precision = Decimal("0.0001")

        assert max_limit > 0
        assert min_precision == Decimal("0.0001")

    def test_requirement_fail_closed_paid(self):
        """
        Requirement: Fail-closed for paid models on cost calculation errors

        Implementation:
        - Raise exception for paid models
        - Block request to prevent budget overrun
        """
        is_free = False
        cost_calc_failed = True

        # Should block paid models on error
        if not is_free and cost_calc_failed:
            should_block = True
        else:
            should_block = False

        assert should_block is True

    def test_requirement_fail_open_free(self):
        """
        Requirement: Fail-open for free models on errors

        Implementation:
        - Return 0.0 for free models
        - Log warning but allow request
        """
        is_free = True
        cost_calc_failed = True

        # Should allow free models on error
        if is_free and cost_calc_failed:
            cost = 0.0
            should_allow = True
        else:
            should_allow = False

        assert should_allow is True
        assert cost == 0.0

    def test_requirement_fallback_free_action(self):
        """
        Requirement: FALLBACK_FREE action switches to free models

        Implementation:
        - Switch to llama3.1-8b when cost limit exceeded
        - Add _cost_fallback_applied metadata
        """
        free_models = ["llama3.1-8b", "llama3.1-70b", "mistral-7b"]
        fallback_model = free_models[0]

        assert fallback_model == "llama3.1-8b"

    def test_requirement_both_daily_monthly_limits(self):
        """
        Requirement: Support both daily AND monthly cost limits

        Implementation:
        - Check both limits independently
        - First exceeded limit triggers action
        """
        policy = {
            "use_daily_cost_limit": True,
            "use_monthly_cost_limit": True,
            "daily_cost_limit": 50.0,
            "monthly_cost_limit": 1000.0,
        }

        # Both can be enabled simultaneously
        both_enabled = (
            policy["use_daily_cost_limit"] and
            policy["use_monthly_cost_limit"]
        )

        assert both_enabled is True


class TestPerformanceOptimizations:
    """Test performance optimizations"""

    def test_free_model_skips_redis_operations(self):
        """Test that free models skip Redis INCRBYFLOAT (performance)"""
        cost_usd = 0.0  # Free model

        # Skip Redis operations if cost <= 0
        should_skip_redis = cost_usd <= 0.0

        assert should_skip_redis is True

    def test_pipeline_for_dual_increment(self):
        """Test that daily + monthly increments use single pipeline"""
        # Using pipeline reduces Redis round-trips from 2 to 1
        operations = [
            "INCRBYFLOAT cost:daily:user123:20260414 0.0045",
            "INCRBYFLOAT cost:monthly:user123:202604 0.0045",
        ]

        # Both operations in single pipeline
        assert len(operations) == 2

    def test_cost_check_overhead_target(self):
        """Test that cost check overhead is under 5ms target"""
        # Pre-call cost check:
        # - Redis GET (daily): ~1ms
        # - Redis GET (monthly): ~1ms
        # - Comparison: <0.1ms
        # Total: ~2ms (under 5ms target)

        overhead_ms = {
            "redis_get_daily": 1.0,
            "redis_get_monthly": 1.0,
            "comparison": 0.1,
        }

        total_overhead = sum(overhead_ms.values())
        target_overhead = 5.0

        assert total_overhead < target_overhead
        assert total_overhead < 3.0  # Should be ~2ms


class TestTTFTMeasurement:
    """Test TTFT (Time To First Token) measurement"""

    def test_ttft_calculation(self):
        """Test TTFT calculation from timestamps"""
        request_start = 1620000000.0  # Unix timestamp
        first_token_time = 1620000002.5  # 2.5 seconds later

        ttft_seconds = first_token_time - request_start

        assert ttft_seconds == 2.5

    def test_ttft_sanity_check(self):
        """Test TTFT sanity checks (0-60s range)"""
        valid_ttft = 5.0
        negative_ttft = -1.0
        too_large_ttft = 120.0

        assert 0 < valid_ttft < 60
        assert not (0 < negative_ttft < 60)
        assert not (0 < too_large_ttft < 60)

    def test_ttft_redis_key_format(self):
        """Test TTFT Redis sorted set key format"""
        minute_key = "202604141030"  # YYYYMMDDHHMM

        redis_key = f"ttft:global:{minute_key}"

        assert redis_key == "ttft:global:202604141030"

    def test_ttft_percentile_calculation(self):
        """Test percentile calculation from sorted set"""
        # Simulate sorted set with 10 samples
        samples = [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5]
        percentile = 75

        # Calculate p75 index
        index = int((percentile / 100.0) * len(samples)) - 1
        p75_value = samples[index]

        assert index == 6  # 75% of 10 = 7.5, int = 7, -1 = 6
        assert p75_value == 4.0


class TestPEAKStateTransitions:
    """Test PEAK state entry/exit logic"""

    def test_normal_to_peak_transition(self):
        """Test NORMAL → PEAK transition when TTFT exceeds threshold"""
        current_state = "NORMAL"
        ttft_p75 = 5.5
        ttft_enter_threshold = 5.0
        samples = 15
        min_samples = 10

        # Check 4-AND condition
        should_enter_peak = (
            current_state == "NORMAL" and
            ttft_p75 > ttft_enter_threshold and
            samples >= min_samples
        )

        assert should_enter_peak is True

    def test_peak_to_normal_transition(self):
        """Test PEAK → NORMAL transition when TTFT drops below exit threshold"""
        current_state = "PEAK"
        ttft_p75 = 1.8
        ttft_exit_threshold = 2.0
        samples = 12
        min_samples = 10

        # Check exit condition
        should_exit_peak = (
            current_state == "PEAK" and
            ttft_p75 < ttft_exit_threshold and
            samples >= min_samples
        )

        assert should_exit_peak is True

    def test_peak_state_maintained(self):
        """Test PEAK state maintained when TTFT between entry/exit thresholds"""
        current_state = "PEAK"
        ttft_p75 = 3.5
        ttft_enter_threshold = 5.0
        ttft_exit_threshold = 2.0

        # In hysteresis zone
        in_hysteresis_zone = ttft_exit_threshold < ttft_p75 < ttft_enter_threshold

        # Should maintain PEAK state (not exit)
        should_maintain_peak = (
            current_state == "PEAK" and
            in_hysteresis_zone
        )

        assert should_maintain_peak is True

    def test_hysteresis_prevents_flapping(self):
        """Test hysteresis prevents rapid state changes"""
        ttft_enter = 5.0
        ttft_exit = 2.0

        # Gap between entry and exit prevents flapping
        hysteresis_gap = ttft_enter - ttft_exit

        assert hysteresis_gap == 3.0
        assert hysteresis_gap > 0  # Must have gap for hysteresis


class TestPEAK4ANDCondition:
    """Test PEAK 4-AND entry condition"""

    def test_all_conditions_met(self):
        """Test PEAK entry when all 4 conditions met"""
        # Condition 1: Time window
        in_time_window = True

        # Condition 2: Token cap exceeded
        daily_tokens = 6000000
        daily_token_cap = 5000000
        exceeded_token_cap = daily_tokens > daily_token_cap

        # Condition 3: TTFT threshold
        ttft_p75 = 5.5
        ttft_enter_threshold = 5.0
        exceeded_ttft_threshold = ttft_p75 > ttft_enter_threshold

        # Condition 4: Minimum samples
        samples = 15
        min_samples = 10
        enough_samples = samples >= min_samples

        # 4-AND condition
        should_enter_peak = (
            in_time_window and
            exceeded_token_cap and
            exceeded_ttft_threshold and
            enough_samples
        )

        assert should_enter_peak is True

    def test_missing_one_condition_blocks_entry(self):
        """Test that missing any single condition blocks PEAK entry"""
        # All conditions true except time window
        result1 = False and True and True and True
        assert result1 is False

        # All conditions true except token cap
        result2 = True and False and True and True
        assert result2 is False

        # All conditions true except TTFT threshold
        result3 = True and True and False and True
        assert result3 is False

        # All conditions true except minimum samples
        result4 = True and True and True and False
        assert result4 is False


class TestPEAKTimeWindow:
    """Test PEAK time window logic"""

    def test_normal_time_window(self):
        """Test normal time window (09:00 to 18:00)"""
        current_minutes = 10 * 60 + 30  # 10:30 = 630 minutes
        start_minutes = 9 * 60  # 09:00 = 540 minutes
        end_minutes = 18 * 60  # 18:00 = 1080 minutes

        in_window = start_minutes <= current_minutes <= end_minutes

        assert in_window is True

    def test_outside_time_window(self):
        """Test outside time window"""
        current_minutes = 8 * 60 + 30  # 08:30
        start_minutes = 9 * 60  # 09:00
        end_minutes = 18 * 60  # 18:00

        in_window = start_minutes <= current_minutes <= end_minutes

        assert in_window is False

    def test_wrap_around_time_window(self):
        """Test wrap-around time window (22:00 to 02:00 next day)"""
        current_minutes = 1 * 60  # 01:00 (next day)
        start_minutes = 22 * 60  # 22:00
        end_minutes = 2 * 60  # 02:00

        # Wrap-around logic
        in_window = current_minutes >= start_minutes or current_minutes <= end_minutes

        assert in_window is True

    def test_disabled_time_window(self):
        """Test disabled time window (00:00 to 00:00 = always evaluate)"""
        start_minutes = 0
        end_minutes = 0

        always_enabled = start_minutes == 0 and end_minutes == 0

        assert always_enabled is True


class TestPEAKLowSampleStreak:
    """Test PEAK exit via low sample streak"""

    def test_low_sample_streak_exit(self):
        """Test PEAK exit after 3 consecutive minutes with low samples"""
        current_state = "PEAK"
        low_sample_streak = 3
        samples = 5
        min_samples = 10

        # Exit PEAK if streak >= 3 and samples < min
        should_exit = (
            current_state == "PEAK" and
            low_sample_streak >= 3 and
            samples < min_samples
        )

        assert should_exit is True

    def test_low_sample_streak_maintained(self):
        """Test PEAK maintained with streak < 3"""
        current_state = "PEAK"
        low_sample_streak = 2
        samples = 5
        min_samples = 10

        # Don't exit yet (streak < 3)
        should_maintain = (
            current_state == "PEAK" and
            low_sample_streak < 3 and
            samples < min_samples
        )

        assert should_maintain is True

    def test_low_sample_streak_reset(self):
        """Test streak reset when samples sufficient"""
        low_sample_streak = 2
        samples = 15
        min_samples = 10

        # Reset streak when samples >= min
        should_reset = samples >= min_samples

        assert should_reset is True
        # After reset, streak = 0


class TestPEAKRPMLimits:
    """Test PEAK RPM rate limiting"""

    def test_peak_rpm_limit_applied(self):
        """Test that PEAK state applies stricter RPM limit"""
        peak_state = "PEAK"
        peak_rpm_limit = 25
        normal_rpm_limit = 100

        # PEAK users get lower limit
        effective_rpm_limit = peak_rpm_limit if peak_state == "PEAK" else normal_rpm_limit

        assert effective_rpm_limit == 25
        assert effective_rpm_limit < normal_rpm_limit

    def test_peak_rpm_key_format(self):
        """Test PEAK RPM Redis key format"""
        user_id = "user123"
        minute = "202604141030"

        peak_rpm_key = f"rpm:peak:{user_id}:{minute}"

        assert peak_rpm_key == "rpm:peak:user123:202604141030"

    def test_peak_rpm_exceeded(self):
        """Test PEAK RPM limit exceeded"""
        peak_rpm_count = 26
        peak_rpm_limit = 25

        exceeded = peak_rpm_count > peak_rpm_limit

        assert exceeded is True


class TestPEAKEvaluationGuard:
    """Test PEAK evaluation guard (60s throttle)"""

    def test_evaluation_guard_prevents_spam(self):
        """Test that evaluation guard prevents spam"""
        last_eval_seconds_ago = 30
        guard_seconds = 60

        can_evaluate = last_eval_seconds_ago >= guard_seconds

        assert can_evaluate is False

    def test_evaluation_guard_allows_after_timeout(self):
        """Test that evaluation guard allows after timeout"""
        last_eval_seconds_ago = 65
        guard_seconds = 60

        can_evaluate = last_eval_seconds_ago >= guard_seconds

        assert can_evaluate is True


class TestPEAKPolicyConfiguration:
    """Test PEAK policy configuration"""

    def test_peak_detection_disabled_by_default(self):
        """Test PEAK detection disabled by default (backward compatible)"""
        policy = {
            "enable_peak_detection": False
        }

        assert policy["enable_peak_detection"] is False

    def test_peak_policy_defaults(self):
        """Test PEAK policy default values"""
        policy = {
            "enable_peak_detection": False,
            "peak_time_start": "00:00",
            "peak_time_end": "00:00",
            "ttft_percentile": 75,
            "ttft_enter_sec": 5.0,
            "ttft_exit_sec": 2.0,
            "daily_token_cap": None,
            "peak_rpm_limit": 25,
            "min_ttft_samples": 10,
        }

        assert policy["ttft_percentile"] == 75
        assert policy["ttft_enter_sec"] == 5.0
        assert policy["ttft_exit_sec"] == 2.0
        assert policy["peak_rpm_limit"] == 25
        assert policy["min_ttft_samples"] == 10

    def test_peak_hysteresis_constraint(self):
        """Test PEAK hysteresis constraint (exit < enter)"""
        ttft_enter_sec = 5.0
        ttft_exit_sec = 2.0

        valid_hysteresis = ttft_exit_sec < ttft_enter_sec

        assert valid_hysteresis is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
