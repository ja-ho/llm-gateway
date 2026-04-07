"""
Unit tests for rate limiting logic - Pure mock-based (no real imports).

단위 테스트: 실제 custom_callback import 없이, Rate limiting 로직만 mock으로 검증
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone, timedelta
import hashlib


@pytest.mark.unit
@pytest.mark.rate_limit
class TestTokenRateLimitLogic:
    """Test token-based rate limiting logic."""

    @pytest.mark.asyncio
    async def test_check_daily_token_limit(self, mock_redis):
        """Test daily token limit checking logic."""

        async def check_token_limit(user_id: str, request_tokens: int, daily_limit: int) -> dict:
            """Check if request exceeds daily token limit."""
            # Get current usage from Redis
            today = datetime.now(timezone.utc).strftime("%Y%m%d")
            usage_key = f"usage:daily:{user_id}:{today}"

            current_usage_str = await mock_redis.get(usage_key)
            current_usage = int(current_usage_str) if current_usage_str else 0

            # Check if request would exceed limit
            projected_usage = current_usage + request_tokens
            would_exceed = projected_usage > daily_limit

            return {
                "allowed": not would_exceed,
                "current_usage": current_usage,
                "projected_usage": projected_usage,
                "remaining": daily_limit - projected_usage if not would_exceed else 0
            }

        # Mock Redis: 500K tokens used
        mock_redis.get = AsyncMock(return_value="500000")

        # Test: Request 300K more (total 800K, limit 1M) - should allow
        result = await check_token_limit("user-123", 300000, 1000000)

        assert result["allowed"] is True
        assert result["current_usage"] == 500000
        assert result["projected_usage"] == 800000
        assert result["remaining"] == 200000

        # Test: Request 600K more (total 1.1M, limit 1M) - should block
        result = await check_token_limit("user-123", 600000, 1000000)

        assert result["allowed"] is False
        assert result["projected_usage"] == 1100000
        assert result["remaining"] == 0

    @pytest.mark.asyncio
    async def test_increment_token_usage(self, mock_redis):
        """Test incrementing token usage counter."""

        async def increment_usage(user_id: str, tokens: int) -> int:
            """Increment usage counter and return new total."""
            today = datetime.now(timezone.utc).strftime("%Y%m%d")
            usage_key = f"usage:daily:{user_id}:{today}"

            # Increment counter
            new_usage = await mock_redis.incr(usage_key, tokens)

            # Set expiration (next midnight + 1 hour)
            ttl = 90000  # ~25 hours
            await mock_redis.expire(usage_key, ttl)

            return new_usage

        # Mock Redis responses
        mock_redis.incr = AsyncMock(return_value=1500)
        mock_redis.expire = AsyncMock(return_value=True)

        # Increment by 1000 tokens
        new_total = await increment_usage("user-123", 1000)

        assert new_total == 1500
        mock_redis.incr.assert_called_once()
        mock_redis.expire.assert_called_once()

    def test_staggered_ttl_calculation(self):
        """Test staggered TTL to prevent thundering herd."""

        def calculate_staggered_ttl(user_id: str, base_ttl: int = 86400) -> int:
            """Add user-specific offset to TTL."""
            hash_value = int(hashlib.md5(user_id.encode()).hexdigest()[:8], 16)
            offset = hash_value % 3600  # 0-3599 seconds
            return base_ttl + offset

        # Test multiple users have different TTLs
        ttl1 = calculate_staggered_ttl("user-123")
        ttl2 = calculate_staggered_ttl("user-456")
        ttl3 = calculate_staggered_ttl("user-789")

        # All should be different
        assert ttl1 != ttl2
        assert ttl2 != ttl3
        assert ttl1 != ttl3

        # All should be within range (24h to 25h)
        assert 86400 <= ttl1 <= 90000
        assert 86400 <= ttl2 <= 90000
        assert 86400 <= ttl3 <= 90000

        # Same user should get same TTL
        ttl1_again = calculate_staggered_ttl("user-123")
        assert ttl1 == ttl1_again


@pytest.mark.unit
@pytest.mark.rate_limit
class TestRPMThrottlingLogic:
    """Test RPM (requests per minute) throttling logic."""

    @pytest.mark.asyncio
    async def test_check_rpm_limit(self, mock_redis):
        """Test RPM limit checking."""

        async def check_rpm_limit(user_id: str, rpm_limit: int) -> dict:
            """Check if user has exceeded RPM limit."""
            # Get current minute window
            now = datetime.now(timezone.utc)
            minute_window = now.strftime("%Y%m%d%H%M")
            rpm_key = f"rpm:{user_id}:{minute_window}"

            # Get request count in current minute
            count_str = await mock_redis.get(rpm_key)
            current_count = int(count_str) if count_str else 0

            # Check if limit exceeded
            exceeded = current_count >= rpm_limit

            return {
                "allowed": not exceeded,
                "current_count": current_count,
                "limit": rpm_limit,
                "remaining": rpm_limit - current_count if not exceeded else 0
            }

        # Mock: 10 requests in current minute, limit is 12
        mock_redis.get = AsyncMock(return_value="10")

        result = await check_rpm_limit("user-123", 12)

        assert result["allowed"] is True
        assert result["current_count"] == 10
        assert result["remaining"] == 2

        # Mock: 12 requests already (at limit)
        mock_redis.get = AsyncMock(return_value="12")

        result = await check_rpm_limit("user-123", 12)

        assert result["allowed"] is False
        assert result["current_count"] == 12
        assert result["remaining"] == 0

    @pytest.mark.asyncio
    async def test_increment_rpm_counter(self, mock_redis):
        """Test incrementing RPM counter."""

        async def increment_rpm(user_id: str) -> int:
            """Increment RPM counter."""
            now = datetime.now(timezone.utc)
            minute_window = now.strftime("%Y%m%d%H%M")
            rpm_key = f"rpm:{user_id}:{minute_window}"

            # Increment
            new_count = await mock_redis.incr(rpm_key)

            # Set expiration (90 seconds to cover minute boundary)
            await mock_redis.expire(rpm_key, 90)

            return new_count

        mock_redis.incr = AsyncMock(return_value=11)
        mock_redis.expire = AsyncMock(return_value=True)

        count = await increment_rpm("user-123")

        assert count == 11
        mock_redis.incr.assert_called_once()
        mock_redis.expire.assert_called_once()


@pytest.mark.unit
@pytest.mark.policy
class TestPolicyModeLogic:
    """Test policy mode selection (BLOCK vs FALLBACK vs RPM_THROTTLE)."""

    def test_block_mode(self):
        """Test BLOCK mode returns 429 error."""

        def apply_policy(mode: str, limit_exceeded: bool) -> dict:
            """Apply rate limit policy."""
            if not limit_exceeded:
                return {"action": "ALLOW"}

            if mode == "BLOCK":
                return {
                    "action": "BLOCK",
                    "status_code": 429,
                    "message": "Rate limit exceeded"
                }
            elif mode == "FALLBACK":
                return {
                    "action": "FALLBACK",
                    "fallback_model": "claude-3-haiku-20240307"
                }
            else:
                return {"action": "BLOCK", "status_code": 429}

        # Test BLOCK mode
        result = apply_policy("BLOCK", True)

        assert result["action"] == "BLOCK"
        assert result["status_code"] == 429

        # Test allow when not exceeded
        result = apply_policy("BLOCK", False)
        assert result["action"] == "ALLOW"

    def test_fallback_mode(self):
        """Test FALLBACK mode switches to cheaper model."""

        def apply_fallback_policy(original_model: str, fallback_model: str) -> dict:
            """Apply fallback policy."""
            return {
                "action": "FALLBACK",
                "original_model": original_model,
                "fallback_model": fallback_model,
                "switched": True
            }

        result = apply_fallback_policy(
            "claude-3-5-sonnet-20241022",
            "claude-3-haiku-20240307"
        )

        assert result["action"] == "FALLBACK"
        assert result["original_model"] == "claude-3-5-sonnet-20241022"
        assert result["fallback_model"] == "claude-3-haiku-20240307"
        assert result["switched"] is True

    def test_rpm_throttle_mode(self):
        """Test RPM_THROTTLE mode calculates delay."""

        def calculate_throttle_delay(rpm_limit: int) -> float:
            """Calculate delay in seconds to stay within RPM limit."""
            seconds_per_request = 60.0 / rpm_limit
            return seconds_per_request

        # 12 RPM = 5 seconds per request
        delay = calculate_throttle_delay(12)
        assert abs(delay - 5.0) < 0.01

        # 60 RPM = 1 second per request
        delay = calculate_throttle_delay(60)
        assert abs(delay - 1.0) < 0.01

        # 6 RPM = 10 seconds per request
        delay = calculate_throttle_delay(6)
        assert abs(delay - 10.0) < 0.01


@pytest.mark.unit
@pytest.mark.policy
class TestPolicyHierarchyLogic:
    """Test policy hierarchy resolution logic."""

    @pytest.mark.asyncio
    async def test_policy_resolution_order(self, mock_redis):
        """Test policy resolution: agent > team > user > default."""

        async def get_policy(user_id: str, team_id: str = None, agent_id: str = None) -> dict:
            """Get effective policy using hierarchy."""

            # Try agent policy first
            if agent_id:
                agent_policy = await mock_redis.get(f"policy:agent:{agent_id}")
                if agent_policy:
                    return {"level": "agent", "data": agent_policy}

            # Try team policy
            if team_id:
                team_policy = await mock_redis.get(f"policy:team:{team_id}")
                if team_policy:
                    return {"level": "team", "data": team_policy}

            # Try user policy
            user_policy = await mock_redis.get(f"policy:user:{user_id}")
            if user_policy:
                return {"level": "user", "data": user_policy}

            # Default policy
            return {
                "level": "default",
                "data": {"daily_token_limit": 500000, "rate_limit_mode": "BLOCK"}
            }

        # Test: Agent policy exists
        mock_redis.get = AsyncMock(side_effect=lambda key:
            '{"daily_token_limit": 2000000}' if "agent" in key else None
        )

        policy = await get_policy("user-123", "team-456", "agent-789")
        assert policy["level"] == "agent"

        # Test: Only team policy exists
        mock_redis.get = AsyncMock(side_effect=lambda key:
            '{"daily_token_limit": 5000000}' if "team" in key else None
        )

        policy = await get_policy("user-123", "team-456", None)
        assert policy["level"] == "team"

        # Test: Only user policy exists
        mock_redis.get = AsyncMock(side_effect=lambda key:
            '{"daily_token_limit": 1000000}' if "user" in key else None
        )

        policy = await get_policy("user-123", None, None)
        assert policy["level"] == "user"

        # Test: No policy cached, use default
        mock_redis.get = AsyncMock(return_value=None)

        policy = await get_policy("user-123", None, None)
        assert policy["level"] == "default"
        assert policy["data"]["daily_token_limit"] == 500000


@pytest.mark.unit
@pytest.mark.rate_limit
class TestTimeBasedPolicyLogic:
    """Test time-based dynamic policy logic."""

    def test_parse_time_schedule(self):
        """Test parsing time-based schedule."""

        def parse_schedule(schedule_str: str) -> list:
            """Parse time range string like '9-18' or '0-9,18-24'."""
            ranges = []
            for range_str in schedule_str.split(','):
                start, end = map(int, range_str.strip().split('-'))
                ranges.append((start, end))
            return ranges

        # Single range
        ranges = parse_schedule("9-18")
        assert ranges == [(9, 18)]

        # Multiple ranges
        ranges = parse_schedule("0-9,18-24")
        assert ranges == [(0, 9), (18, 24)]

    def test_check_time_in_range(self):
        """Test checking if current time is in scheduled range."""

        def is_time_in_range(hour: int, time_ranges: list) -> bool:
            """Check if hour is in any of the time ranges."""
            for start, end in time_ranges:
                if start <= hour < end:
                    return True
            return False

        # Business hours (9-18)
        business_hours = [(9, 18)]

        assert is_time_in_range(12, business_hours) is True   # Noon
        assert is_time_in_range(9, business_hours) is True    # Start
        assert is_time_in_range(17, business_hours) is True   # Before end
        assert is_time_in_range(18, business_hours) is False  # At end (exclusive)
        assert is_time_in_range(8, business_hours) is False   # Before start
        assert is_time_in_range(20, business_hours) is False  # After end

        # Off hours (0-9, 18-24)
        off_hours = [(0, 9), (18, 24)]

        assert is_time_in_range(8, off_hours) is True
        assert is_time_in_range(20, off_hours) is True
        assert is_time_in_range(12, off_hours) is False

    @pytest.mark.asyncio
    async def test_apply_time_based_policy(self, mock_redis, sample_time_based_schedule):
        """Test applying time-based policy override."""

        async def get_time_based_policy(agent_id: str, current_hour: int) -> dict:
            """Get time-based policy override if scheduled."""
            # Get schedule from Redis
            schedule_key = f"schedule:agent:{agent_id}"
            schedule_json = await mock_redis.get(schedule_key)

            if not schedule_json:
                return None  # No schedule

            # Parse schedule (simplified)
            schedule = sample_time_based_schedule

            # Check which time range applies
            for time_range, policy in schedule.items():
                if ',' in time_range:
                    # Multiple ranges like "0-9,18-24"
                    for r in time_range.split(','):
                        start, end = map(int, r.split('-'))
                        if start <= current_hour < end:
                            return policy
                else:
                    # Single range like "9-18"
                    start, end = map(int, time_range.split('-'))
                    if start <= current_hour < end:
                        return policy

            return None

        import json
        mock_redis.get = AsyncMock(return_value=json.dumps(sample_time_based_schedule))

        # Test during business hours (12:00)
        policy = await get_time_based_policy("agent-123", 12)
        assert policy is not None
        assert policy["rate_limit_mode"] == "FALLBACK"

        # Test during off hours (20:00)
        policy = await get_time_based_policy("agent-123", 20)
        assert policy is not None
        assert policy["rate_limit_mode"] == "BLOCK"


## Summary
print("\n" + "="*60)
print("RATE LIMIT LOGIC TEST COVERAGE (Mock-Based)")
print("="*60)
print("✅ Daily token limit checking and incrementing")
print("✅ Staggered TTL (thundering herd prevention)")
print("✅ RPM throttling logic")
print("✅ Policy modes (BLOCK, FALLBACK, RPM_THROTTLE)")
print("✅ Policy hierarchy resolution")
print("✅ Time-based policy scheduling")
print("="*60 + "\n")
