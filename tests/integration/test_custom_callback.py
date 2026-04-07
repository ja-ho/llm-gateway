"""
Unit tests for custom_callback.py (rate limiting, time-based policies).
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import json


@pytest.mark.unit
@pytest.mark.rate_limit
class TestRateLimiting:
    """Test rate limiting functionality."""

    @pytest.mark.asyncio
    async def test_check_rate_limit_below_threshold(self, sample_user, sample_policy, mock_redis):
        """Test rate limit check when below threshold."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis to return usage below limit
        mock_redis.get = AsyncMock(return_value="500000")  # 500K tokens used

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Policy allows 1M tokens
        result = await handler._check_rate_limit(
            user_id=sample_user["user_id"],
            policy=sample_policy,
            tokens=1000
        )

        assert result["allowed"] is True
        assert result["remaining"] == 500000  # 1M - 500K

    @pytest.mark.asyncio
    async def test_check_rate_limit_exceeded_block_mode(self, sample_user, sample_policy, mock_redis):
        """Test rate limit exceeded with BLOCK mode."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis to return usage above limit
        mock_redis.get = AsyncMock(return_value="1500000")  # 1.5M tokens used

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Policy allows 1M tokens, mode is BLOCK
        result = await handler._check_rate_limit(
            user_id=sample_user["user_id"],
            policy={**sample_policy, "rate_limit_mode": "BLOCK"},
            tokens=1000
        )

        assert result["allowed"] is False
        assert result["action"] == "BLOCK"

    @pytest.mark.asyncio
    async def test_check_rate_limit_exceeded_fallback_mode(self, sample_user, sample_policy, mock_redis):
        """Test rate limit exceeded with FALLBACK mode."""
        from custom_callback import CustomCallbackHandler

        mock_redis.get = AsyncMock(return_value="1500000")

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Policy allows 1M tokens, mode is FALLBACK
        result = await handler._check_rate_limit(
            user_id=sample_user["user_id"],
            policy={
                **sample_policy,
                "rate_limit_mode": "FALLBACK",
                "fallback_model": "claude-3-haiku-20240307"
            },
            tokens=1000
        )

        assert result["allowed"] is True  # Allowed but with fallback
        assert result["action"] == "FALLBACK"
        assert result["fallback_model"] == "claude-3-haiku-20240307"

    @pytest.mark.asyncio
    async def test_rpm_rate_limiting(self, sample_user, sample_policy, mock_redis):
        """Test RPM (requests per minute) rate limiting."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis to return request count
        mock_redis.get = AsyncMock(return_value="95")  # 95 requests in current minute

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Policy allows 100 RPM
        result = await handler._check_rpm_limit(
            user_id=sample_user["user_id"],
            policy={**sample_policy, "rate_limit_rpm": 100}
        )

        assert result["allowed"] is True
        assert result["remaining"] == 5  # 100 - 95

    @pytest.mark.asyncio
    async def test_rpm_rate_limiting_exceeded(self, sample_user, sample_policy, mock_redis):
        """Test RPM limit exceeded."""
        from custom_callback import CustomCallbackHandler

        mock_redis.get = AsyncMock(return_value="105")  # Exceeded

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        result = await handler._check_rpm_limit(
            user_id=sample_user["user_id"],
            policy={**sample_policy, "rate_limit_rpm": 100}
        )

        assert result["allowed"] is False

    @pytest.mark.asyncio
    async def test_increment_usage_counter(self, sample_user, mock_redis):
        """Test incrementing usage counter in Redis."""
        from custom_callback import CustomCallbackHandler

        mock_redis.incr = AsyncMock(return_value=1500)
        mock_redis.expire = AsyncMock(return_value=True)

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        new_usage = await handler._increment_usage(
            user_id=sample_user["user_id"],
            tokens=1000
        )

        assert new_usage == 1500
        mock_redis.incr.assert_called_once()
        mock_redis.expire.assert_called_once()


@pytest.mark.unit
@pytest.mark.policy
class TestPolicyHierarchy:
    """Test policy hierarchy (agent → team → user → default)."""

    @pytest.mark.asyncio
    async def test_get_policy_agent_level(self, sample_agent, sample_team, sample_user, mock_redis):
        """Test policy resolution: agent-level policy takes precedence."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis to return agent policy
        mock_redis.get = AsyncMock(return_value=json.dumps({
            "daily_token_limit": sample_agent["daily_token_limit"],
            "rate_limit_mode": sample_agent["rate_limit_mode"],
        }))

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        policy = await handler._get_policy(
            user_id=sample_user["user_id"],
            agent_id=sample_agent["agent_id"]
        )

        assert policy["daily_token_limit"] == sample_agent["daily_token_limit"]
        assert policy["rate_limit_mode"] == sample_agent["rate_limit_mode"]

    @pytest.mark.asyncio
    async def test_get_policy_team_level(self, sample_team, sample_user, mock_redis):
        """Test policy resolution: team-level when agent not specified."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis: no agent policy, return team policy
        async def mock_get(key):
            if "agent" in key:
                return None
            elif "team" in key:
                return json.dumps({
                    "daily_token_limit": sample_team["daily_token_limit"],
                    "rate_limit_mode": sample_team["rate_limit_mode"],
                })
            return None

        mock_redis.get = mock_get

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        policy = await handler._get_policy(
            user_id=sample_user["user_id"],
            team_id=sample_team["team_id"]
        )

        assert policy["daily_token_limit"] == sample_team["daily_token_limit"]

    @pytest.mark.asyncio
    async def test_get_policy_user_level(self, sample_user, mock_redis):
        """Test policy resolution: user-level fallback."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis: no agent/team, return user policy
        async def mock_get(key):
            if "user" in key:
                return json.dumps({
                    "daily_token_limit": sample_user["daily_token_limit"],
                    "rate_limit_mode": sample_user["rate_limit_mode"],
                })
            return None

        mock_redis.get = mock_get

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        policy = await handler._get_policy(
            user_id=sample_user["user_id"]
        )

        assert policy["daily_token_limit"] == sample_user["daily_token_limit"]

    @pytest.mark.asyncio
    async def test_get_policy_default_fallback(self, mock_redis):
        """Test policy resolution: default fallback when nothing cached."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis: return None for all keys
        mock_redis.get = AsyncMock(return_value=None)

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        policy = await handler._get_policy(user_id="unknown-user")

        # Should return default policy
        assert policy["daily_token_limit"] > 0
        assert policy["rate_limit_mode"] in ["BLOCK", "FALLBACK"]


@pytest.mark.unit
@pytest.mark.policy
class TestTimeBasedPolicy:
    """Test time-based dynamic policy scheduling (P2 feature)."""

    @pytest.mark.asyncio
    async def test_time_based_policy_business_hours(self, sample_agent, sample_time_based_schedule, mock_redis, mock_datetime_now):
        """Test time-based policy during business hours (9-18)."""
        from custom_callback import CustomCallbackHandler

        # Mock Redis to return schedule
        mock_redis.get = AsyncMock(return_value=json.dumps(sample_time_based_schedule))

        # Mock datetime to 12:00 (business hours)
        fixed_time = datetime(2026, 4, 7, 12, 0, 0, tzinfo=timezone.utc)

        with patch("custom_callback.datetime") as mock_dt:
            mock_dt.now.return_value = fixed_time
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            handler = CustomCallbackHandler()
            handler.redis_client = mock_redis

            policy = await handler._get_time_based_policy(
                policy={"rate_limit_mode": "BLOCK"},
                agent_id=sample_agent["agent_id"]
            )

            # Should apply 9-18 schedule
            assert policy["rate_limit_mode"] == "FALLBACK"
            assert policy["fallback_model"] == "claude-3-haiku-20240307"

    @pytest.mark.asyncio
    async def test_time_based_policy_off_hours(self, sample_agent, sample_time_based_schedule, mock_redis):
        """Test time-based policy during off hours (0-9, 18-24)."""
        from custom_callback import CustomCallbackHandler

        mock_redis.get = AsyncMock(return_value=json.dumps(sample_time_based_schedule))

        # Mock datetime to 22:00 (off hours)
        fixed_time = datetime(2026, 4, 7, 22, 0, 0, tzinfo=timezone.utc)

        with patch("custom_callback.datetime") as mock_dt:
            mock_dt.now.return_value = fixed_time
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            handler = CustomCallbackHandler()
            handler.redis_client = mock_redis

            policy = await handler._get_time_based_policy(
                policy={"rate_limit_mode": "FALLBACK"},
                agent_id=sample_agent["agent_id"]
            )

            # Should apply 0-9,18-24 schedule
            assert policy["rate_limit_mode"] == "BLOCK"
            assert "claude-3-5-sonnet-20241022" not in policy["allowed_models"]

    @pytest.mark.asyncio
    async def test_time_based_policy_no_schedule(self, sample_agent, mock_redis):
        """Test time-based policy when no schedule is set."""
        from custom_callback import CustomCallbackHandler

        mock_redis.get = AsyncMock(return_value=None)  # No schedule

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        original_policy = {"rate_limit_mode": "BLOCK"}
        policy = await handler._get_time_based_policy(
            policy=original_policy,
            agent_id=sample_agent["agent_id"]
        )

        # Should return original policy unchanged
        assert policy == original_policy


@pytest.mark.unit
@pytest.mark.rate_limit
class TestUsageTracking:
    """Test usage tracking and logging."""

    @pytest.mark.asyncio
    async def test_log_usage_to_kafka(self, sample_usage_log, mock_kafka_producer):
        """Test logging usage to Kafka."""
        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()
        handler.kafka_producer = mock_kafka_producer

        await handler._log_usage_to_kafka(sample_usage_log)

        # Verify Kafka message was sent
        mock_kafka_producer.send.assert_called_once()
        call_args = mock_kafka_producer.send.call_args

        assert call_args[0][0] == "litellm-logs"  # Topic name
        message = json.loads(call_args[1]["value"])
        assert message["user_id"] == sample_usage_log["user_id"]
        assert message["model"] == sample_usage_log["model"]

    @pytest.mark.asyncio
    async def test_log_usage_stdout(self, sample_usage_log, capsys):
        """Test logging usage to stdout (Vector collection)."""
        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()

        await handler._log_usage_to_stdout(sample_usage_log)

        # Capture stdout
        captured = capsys.readouterr()
        log_output = json.loads(captured.out)

        assert log_output["event_type"] == "llm_usage"
        assert log_output["user_id"] == sample_usage_log["user_id"]
        assert log_output["tokens"]["total"] == sample_usage_log["total_tokens"]

    @pytest.mark.asyncio
    async def test_calculate_cost(self, sample_usage_log):
        """Test cost calculation for different models."""
        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()

        # Claude 3.5 Sonnet pricing
        cost = handler._calculate_cost(
            model="claude-3-5-sonnet-20241022",
            prompt_tokens=sample_usage_log["prompt_tokens"],
            completion_tokens=sample_usage_log["completion_tokens"]
        )

        # $3/M prompt, $15/M completion
        expected_cost = (1500 * 0.003 / 1000) + (500 * 0.015 / 1000)
        assert abs(cost - expected_cost) < 0.0001  # Float comparison

    @pytest.mark.asyncio
    async def test_track_fallback_rate(self, mock_redis):
        """Test tracking fallback rate for monitoring."""
        from custom_callback import CustomCallbackHandler

        mock_redis.incr = AsyncMock(return_value=1)

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        await handler._track_fallback(
            agent_id="agent-123",
            fallback_triggered=True
        )

        # Verify Redis counter incremented
        mock_redis.incr.assert_called()
        call_args = str(mock_redis.incr.call_args)
        assert "fallback" in call_args.lower()
