"""
Unit tests for Migration 006: Budget-Based Rate Limiting Features

Test Coverage:
- Budget percentage calculation
- Budget warning headers generation
- Budget-based model transformation
- Cost limit actions (BLOCK_WITH_SUGGESTION, AUTO_TRANSFORM)
- User cost query API
- Admin budget threshold management
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone


# ============================================================================
# Test Budget Percentage Calculation
# ============================================================================

@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_percentage_daily():
    """Test daily budget percentage calculation"""
    from redis_manager import EnterpriseRedisManager

    # Mock Redis
    mock_redis = AsyncMock()
    redis_manager = EnterpriseRedisManager(redis=mock_redis)

    # Mock get_daily_cost to return $8.00
    with patch.object(redis_manager, 'get_daily_cost', return_value=8.0):
        policy = {
            "use_daily_cost_limit": True,
            "daily_cost_limit": 10.0
        }

        result = await redis_manager.get_budget_percentage("user_123", policy, "daily")

        assert result == 80.0  # 8.0 / 10.0 * 100 = 80%


@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_percentage_monthly():
    """Test monthly budget percentage calculation"""
    from redis_manager import EnterpriseRedisManager

    mock_redis = AsyncMock()
    redis_manager = EnterpriseRedisManager(redis=mock_redis)

    # Mock get_monthly_cost to return $45.00
    with patch.object(redis_manager, 'get_monthly_cost', return_value=45.0):
        policy = {
            "use_monthly_cost_limit": True,
            "monthly_cost_limit": 50.0
        }

        result = await redis_manager.get_budget_percentage("user_123", policy, "monthly")

        assert result == 90.0  # 45.0 / 50.0 * 100 = 90%


@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_percentage_no_limit():
    """Test budget percentage returns None when limits not configured"""
    from redis_manager import EnterpriseRedisManager

    mock_redis = AsyncMock()
    redis_manager = EnterpriseRedisManager(redis=mock_redis)

    policy = {
        "use_daily_cost_limit": False,  # Not enabled
        "daily_cost_limit": 0.0
    }

    result = await redis_manager.get_budget_percentage("user_123", policy, "daily")

    assert result is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_percentage_zero_limit():
    """Test budget percentage returns None when limit is zero"""
    from redis_manager import EnterpriseRedisManager

    mock_redis = AsyncMock()
    redis_manager = EnterpriseRedisManager(redis=mock_redis)

    with patch.object(redis_manager, 'get_daily_cost', return_value=5.0):
        policy = {
            "use_daily_cost_limit": True,
            "daily_cost_limit": 0.0  # Zero limit
        }

        result = await redis_manager.get_budget_percentage("user_123", policy, "daily")

        assert result is None


# ============================================================================
# Test Budget Warning Headers
# ============================================================================

@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_warning_at_80_percent():
    """Test budget warning headers are added at 80% usage"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    # Mock Redis get for thresholds
    with patch.object(redis_manager.redis, 'get', side_effect=[b'80', b'90']):
        # Mock budget percentage calculation
        with patch.object(redis_manager, 'get_budget_percentage', side_effect=[82.0, None]):
            with patch.object(redis_manager, 'get_daily_cost', return_value=8.2):
                policy = {
                    "use_daily_cost_limit": True,
                    "daily_cost_limit": 10.0
                }

                response_headers = {}
                await callback._add_budget_warning_headers("user_123", policy, response_headers)

                assert "X-Budget-Warning" in response_headers
                assert response_headers["X-Budget-Warning"] == "82"
                assert response_headers["X-Budget-Status"] == "warning"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_warning_at_90_percent():
    """Test budget warning shows critical status at 90% usage"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    with patch.object(redis_manager.redis, 'get', side_effect=[b'80', b'90']):
        with patch.object(redis_manager, 'get_budget_percentage', side_effect=[None, 95.0]):
            with patch.object(redis_manager, 'get_monthly_cost', return_value=47.5):
                policy = {
                    "use_monthly_cost_limit": True,
                    "monthly_cost_limit": 50.0
                }

                response_headers = {}
                await callback._add_budget_warning_headers("user_123", policy, response_headers)

                assert response_headers["X-Budget-Warning"] == "95"
                assert response_headers["X-Budget-Status"] == "critical"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_no_warning_under_threshold():
    """Test no budget warning headers when under 80%"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    with patch.object(redis_manager.redis, 'get', side_effect=[b'80', b'90']):
        with patch.object(redis_manager, 'get_budget_percentage', side_effect=[50.0, None]):
            policy = {
                "use_daily_cost_limit": True,
                "daily_cost_limit": 10.0
            }

            response_headers = {}
            await callback._add_budget_warning_headers("user_123", policy, response_headers)

            # No headers should be added under threshold
            assert "X-Budget-Warning" not in response_headers


# ============================================================================
# Test Budget-Based Transformation
# ============================================================================

@pytest.mark.unit
@pytest.mark.asyncio
async def test_transformation_chain_budget_aware():
    """Test budget-aware transformation chain routing"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    # User at 60% budget → should skip opus (50% threshold), use sonnet
    with patch.object(redis_manager, 'get_budget_percentage', side_effect=[60.0, None]):
        policy = {
            "budget_over_action": "AUTO_TRANSFORM",
            "transformation_chain": [
                {"model": "claude-opus-4", "budget_threshold_pct": 50},
                {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
                {"model": "llama3.1-70b"}
            ]
        }

        data = {
            "model": "claude-opus-4",
            "metadata": {}
        }

        result = await callback._apply_budget_transformation("user_123", data, policy)

        assert result is True
        assert data["model"] == "claude-3-5-sonnet-20241022"
        assert data["metadata"]["_budget_transformed"] is True
        assert data["metadata"]["_original_model"] == "claude-opus-4"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_transformation_at_85_percent():
    """Test transformation routes to haiku at 85% budget"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    # User at 85% budget → skip opus (50%), skip sonnet (80%), use haiku
    with patch.object(redis_manager, 'get_budget_percentage', side_effect=[85.0, None]):
        policy = {
            "budget_over_action": "AUTO_TRANSFORM",
            "transformation_chain": [
                {"model": "claude-opus-4", "budget_threshold_pct": 50},
                {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
                {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
                {"model": "llama3.1-70b"}
            ]
        }

        data = {"model": "claude-opus-4", "metadata": {}}

        result = await callback._apply_budget_transformation("user_123", data, policy)

        assert result is True
        assert data["model"] == "claude-3-5-haiku-20241022"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_no_transformation_when_disabled():
    """Test no transformation when budget_over_action is not AUTO_TRANSFORM"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    policy = {
        "budget_over_action": "BLOCK",  # Not AUTO_TRANSFORM
        "transformation_chain": [
            {"model": "claude-opus-4", "budget_threshold_pct": 50}
        ]
    }

    data = {"model": "claude-opus-4", "metadata": {}}

    result = await callback._apply_budget_transformation("user_123", data, policy)

    assert result is False
    assert data["model"] == "claude-opus-4"  # Unchanged


# ============================================================================
# Test Cost Limit Actions
# ============================================================================

@pytest.mark.unit
@pytest.mark.asyncio
async def test_block_with_suggestion():
    """Test BLOCK_WITH_SUGGESTION action provides free model suggestions"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from fastapi import HTTPException

    callback = EnterpriseTokenLoggerEnhanced()

    policy = {
        "use_daily_cost_limit": True,
        "daily_cost_limit": 10.0,
        "cost_over_limit_action": "BLOCK_WITH_SUGGESTION"
    }

    data = {"model": "claude-opus-4", "metadata": {}}

    with pytest.raises(HTTPException) as exc_info:
        await callback._check_cost_limit(
            user_id="user_123",
            current_cost=12.0,  # Over limit
            policy=policy,
            data=data,
            limit_type="daily"
        )

    assert exc_info.value.status_code == 429
    assert "Suggested free models" in exc_info.value.detail
    assert "llama3.1" in exc_info.value.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_auto_transform_action():
    """Test AUTO_TRANSFORM action applies budget transformation"""
    from custom_callback import EnterpriseTokenLoggerEnhanced
    from redis_manager import redis_manager

    callback = EnterpriseTokenLoggerEnhanced()

    # Mock budget percentage at 60%
    with patch.object(redis_manager, 'get_budget_percentage', side_effect=[60.0, None]):
        policy = {
            "use_daily_cost_limit": True,
            "daily_cost_limit": 10.0,
            "cost_over_limit_action": "AUTO_TRANSFORM",
            "budget_over_action": "AUTO_TRANSFORM",
            "transformation_chain": [
                {"model": "claude-opus-4", "budget_threshold_pct": 50},
                {"model": "claude-3-5-sonnet-20241022"}
            ]
        }

        data = {"model": "claude-opus-4", "metadata": {}}

        result = await callback._check_cost_limit(
            user_id="user_123",
            current_cost=12.0,  # Over limit
            policy=policy,
            data=data,
            limit_type="daily"
        )

        assert result is True
        assert data["model"] == "claude-3-5-sonnet-20241022"
        assert data["metadata"]["_cost_transform_applied"] is True


# ============================================================================
# Test Database Methods
# ============================================================================

@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_global_budget_thresholds():
    """Test retrieving global budget thresholds from database"""
    from database import EnterpriseDatabaseManager

    # Mock database pool
    mock_pool = AsyncMock()
    mock_conn = AsyncMock()
    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    # Mock fetchrow response
    mock_conn.fetchrow.return_value = {
        "threshold_1": 75,
        "threshold_2": 85
    }

    db_manager = EnterpriseDatabaseManager(
        host="localhost",
        port=5432,
        database="test",
        user="test",
        password="test"
    )
    db_manager.pool = mock_pool

    result = await db_manager.get_global_budget_thresholds()

    assert result["threshold_1"] == 75
    assert result["threshold_2"] == 85


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_global_budget_thresholds_defaults():
    """Test default thresholds when database has no config"""
    from database import EnterpriseDatabaseManager

    mock_pool = AsyncMock()
    mock_conn = AsyncMock()
    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn
    mock_conn.fetchrow.return_value = None  # No config row

    db_manager = EnterpriseDatabaseManager(
        host="localhost",
        port=5432,
        database="test",
        user="test",
        password="test"
    )
    db_manager.pool = mock_pool

    result = await db_manager.get_global_budget_thresholds()

    # Should return defaults
    assert result["threshold_1"] == 80
    assert result["threshold_2"] == 90


# ============================================================================
# Test Fixtures and Utilities
# ============================================================================

@pytest.fixture
def mock_policy():
    """Standard policy for testing"""
    return {
        "use_daily_cost_limit": True,
        "daily_cost_limit": 10.0,
        "use_monthly_cost_limit": True,
        "monthly_cost_limit": 100.0,
        "cost_over_limit_action": "BLOCK",
        "budget_over_action": "AUTO_TRANSFORM",
        "transformation_chain": [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
            {"model": "llama3.1-70b"}
        ]
    }


@pytest.fixture
def mock_request_data():
    """Standard request data for testing"""
    return {
        "model": "claude-opus-4",
        "messages": [{"role": "user", "content": "test"}],
        "metadata": {}
    }
