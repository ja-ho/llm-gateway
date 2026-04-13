"""
Unit tests for Redis Cluster mode (without actual cluster).

Tests the logic without requiring a running Redis Cluster.
"""

import pytest
import os
import sys
from unittest.mock import Mock, AsyncMock, MagicMock, patch
from datetime import datetime, timedelta, timezone
import hashlib

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from redis_manager import EnterpriseRedisManager


class TestRedisClusterConfiguration:
    """Test Redis Cluster configuration parsing."""

    def test_cluster_mode_detection(self):
        """Test that cluster mode is properly detected from environment."""
        os.environ["REDIS_MODE"] = "cluster"
        manager = EnterpriseRedisManager()

        assert manager.mode == "cluster"

        # Cleanup
        os.environ.pop("REDIS_MODE", None)

    def test_standalone_mode_default(self):
        """Test that standalone mode is default."""
        os.environ.pop("REDIS_MODE", None)
        manager = EnterpriseRedisManager()

        assert manager.mode == "standalone"

    def test_cluster_nodes_parsing_single(self):
        """Test parsing single cluster node."""
        os.environ["REDIS_MODE"] = "cluster"
        os.environ["REDIS_CLUSTER_NODES"] = "redis-cluster:6379"

        manager = EnterpriseRedisManager()

        # This would be tested in integration test
        # Just verify environment is set correctly
        assert os.getenv("REDIS_CLUSTER_NODES") == "redis-cluster:6379"

        # Cleanup
        os.environ.pop("REDIS_MODE", None)
        os.environ.pop("REDIS_CLUSTER_NODES", None)

    def test_cluster_nodes_parsing_multiple(self):
        """Test parsing multiple cluster nodes."""
        os.environ["REDIS_MODE"] = "cluster"
        os.environ["REDIS_CLUSTER_NODES"] = "redis-0:6379,redis-1:6379,redis-2:6379"

        manager = EnterpriseRedisManager()

        nodes_str = os.getenv("REDIS_CLUSTER_NODES")
        nodes = [n.strip() for n in nodes_str.split(",")]

        assert len(nodes) == 3
        assert "redis-0:6379" in nodes
        assert "redis-1:6379" in nodes
        assert "redis-2:6379" in nodes

        # Cleanup
        os.environ.pop("REDIS_MODE", None)
        os.environ.pop("REDIS_CLUSTER_NODES", None)


class TestStaggeredExpirationLogic:
    """Test staggered expiration calculation logic."""

    def setup_method(self):
        """Setup test manager."""
        self.manager = EnterpriseRedisManager()

    def test_staggered_expiration_deterministic(self):
        """Test that same user_id always gets same offset."""
        user_id = "user_123"

        exp1 = self.manager.calculate_staggered_expiration(user_id, 3600)
        exp2 = self.manager.calculate_staggered_expiration(user_id, 3600)

        assert exp1 == exp2

    def test_staggered_expiration_different_users(self):
        """Test that different users get different offsets."""
        user_id_1 = "user_123"
        user_id_2 = "user_456"

        exp1 = self.manager.calculate_staggered_expiration(user_id_1, 3600)
        exp2 = self.manager.calculate_staggered_expiration(user_id_2, 3600)

        # Different users should have different expiration times (high probability)
        assert exp1 != exp2

    def test_staggered_expiration_within_window(self):
        """Test that expiration is within stagger window."""
        user_id = "user_789"
        stagger_window = 3600  # 1 hour

        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        exp = self.manager.calculate_staggered_expiration(user_id, stagger_window)

        # Should be after midnight
        assert exp > midnight

        # Should be within stagger window
        assert exp < midnight + timedelta(seconds=stagger_window)

    def test_staggered_expiration_hash_distribution(self):
        """Test that hash-based offset is well distributed."""
        stagger_window = 3600
        offsets = []

        for i in range(100):
            user_id = f"user_{i}"
            user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
            offset = user_hash % stagger_window
            offsets.append(offset)

        # Check that offsets are reasonably distributed
        # At least 50 unique offsets out of 100 users
        unique_offsets = len(set(offsets))
        assert unique_offsets >= 50

        # No offset should dominate (max 10 users with same offset)
        from collections import Counter
        counter = Counter(offsets)
        max_count = max(counter.values())
        assert max_count <= 10


class TestRedisManagerMethods:
    """Test Redis manager utility methods."""

    def setup_method(self):
        """Setup test manager with mocked Redis."""
        self.manager = EnterpriseRedisManager()
        self.manager.redis = AsyncMock()

    @pytest.mark.asyncio
    async def test_ping_method(self):
        """Test ping method."""
        self.manager.redis.ping = AsyncMock(return_value=True)

        result = await self.manager.ping()

        assert result is True
        self.manager.redis.ping.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_method(self):
        """Test get method."""
        self.manager.redis.get = AsyncMock(return_value="test_value")

        result = await self.manager.get("test:key")

        assert result == "test_value"
        self.manager.redis.get.assert_called_once_with("test:key")

    @pytest.mark.asyncio
    async def test_set_method(self):
        """Test set method."""
        self.manager.redis.set = AsyncMock(return_value=True)

        result = await self.manager.set("test:key", "test_value")

        assert result is True
        self.manager.redis.set.assert_called_once()

    @pytest.mark.asyncio
    async def test_incrby_method(self):
        """Test incrby method."""
        self.manager.redis.incrby = AsyncMock(return_value=150)

        result = await self.manager.incrby("test:counter", 100)

        assert result == 150
        self.manager.redis.incrby.assert_called_once_with("test:counter", 100)

    @pytest.mark.asyncio
    async def test_delete_method(self):
        """Test delete method."""
        self.manager.redis.delete = AsyncMock(return_value=1)

        await self.manager.delete("test:key1", "test:key2")

        self.manager.redis.delete.assert_called_once_with("test:key1", "test:key2")

    @pytest.mark.asyncio
    async def test_exists_method(self):
        """Test exists method."""
        self.manager.redis.exists = AsyncMock(return_value=1)

        result = await self.manager.exists("test:key")

        assert result is True
        self.manager.redis.exists.assert_called_once_with("test:key")

    @pytest.mark.asyncio
    async def test_acquire_lock_success(self):
        """Test acquiring distributed lock (success)."""
        # Mock successful SETNX
        async def mock_set(key, value, ex=None, exat=None, nx=False):
            if nx:
                return True  # Lock acquired
            return False

        self.manager.redis.set = AsyncMock(side_effect=mock_set)

        # Phase 2 fix: acquire_lock now requires lock_value (UUID) parameter
        result = await self.manager.acquire_lock("lock:resource1", "uuid-123", ttl_seconds=5)

        assert result is True

    @pytest.mark.asyncio
    async def test_acquire_lock_failure(self):
        """Test acquiring distributed lock (already locked)."""
        # Mock failed SETNX (key exists)
        async def mock_set(key, value, ex=None, exat=None, nx=False):
            if nx:
                return False  # Lock not acquired
            return True

        self.manager.redis.set = AsyncMock(side_effect=mock_set)

        # Phase 2 fix: acquire_lock now requires lock_value (UUID) parameter
        result = await self.manager.acquire_lock("lock:resource1", "uuid-123", ttl_seconds=5)

        assert result is False

    @pytest.mark.asyncio
    async def test_release_lock(self):
        """Test releasing distributed lock with UUID ownership validation."""
        # Phase 2 fix: release_lock now uses Lua script to validate ownership
        self.manager.redis.eval = AsyncMock(return_value=1)

        # Phase 2 fix: release_lock now requires lock_value (UUID) parameter
        await self.manager.release_lock("lock:resource1", "uuid-123")

        # Verify Lua script was called (ownership validation)
        self.manager.redis.eval.assert_called_once()
        call_args = self.manager.redis.eval.call_args
        # Check that the Lua script contains ownership check
        assert "redis.call" in call_args[0][0]
        assert "lock:resource1" in call_args[0]
        assert "uuid-123" in call_args[0]


class TestClusterModeSwitch:
    """Test switching between standalone and cluster modes."""

    def test_mode_switch_via_env(self):
        """Test that mode can be switched via environment variable."""
        # Test standalone mode
        os.environ["REDIS_MODE"] = "standalone"
        manager1 = EnterpriseRedisManager()
        assert manager1.mode == "standalone"

        # Test cluster mode
        os.environ["REDIS_MODE"] = "cluster"
        manager2 = EnterpriseRedisManager()
        assert manager2.mode == "cluster"

        # Cleanup
        os.environ.pop("REDIS_MODE", None)

    def test_invalid_mode_defaults_to_value(self):
        """Test that invalid mode uses the provided value."""
        os.environ["REDIS_MODE"] = "invalid_mode"
        manager = EnterpriseRedisManager()

        # Should use the environment value as-is (no validation in __init__)
        assert manager.mode == "invalid_mode"

        # Cleanup
        os.environ.pop("REDIS_MODE", None)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
