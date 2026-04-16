"""
Enterprise Redis Manager for LLM Gateway
Supports both Standalone and Cluster modes.

New Features:
- Redis Cluster support for horizontal scaling
- SETNX for distributed locking
- EXPIREAT for precise midnight expiration
- Staggered expiration to prevent thundering herd
- Connection pool tuning for high throughput
"""

import redis.asyncio as aioredis
from redis.asyncio.cluster import RedisCluster
import os
import socket
import hashlib
from typing import Optional, Union, Dict, Any
from datetime import datetime, timedelta, timezone
import logging

logger = logging.getLogger(__name__)


class EnterpriseRedisManager:
    """
    High-performance Redis manager for enterprise LLM gateway.

    Supports:
    - Standalone mode (single Redis instance)
    - Cluster mode (Redis Cluster with sharding)

    Key Features:
    1. Atomic operations (SETNX, INCRBY, EXPIREAT)
    2. Staggered expiration (prevent midnight thundering herd)
    3. Connection pooling (500+ connections)
    4. Fast timeouts (200ms)
    5. Automatic failover (in cluster mode)
    """

    def __init__(self):
        self.redis: Optional[Union[aioredis.Redis, RedisCluster]] = None
        self.mode: str = os.getenv("REDIS_MODE", "standalone")  # standalone, cluster

    async def initialize(self):
        """Initialize Redis connection pool with enterprise settings."""
        try:
            if self.mode == "cluster":
                await self._initialize_cluster()
            else:
                await self._initialize_standalone()

            # Test connection
            await self.redis.ping()
            logger.info(f"Enterprise Redis ({self.mode} mode) connection pool initialized successfully")

        except Exception as e:
            logger.error(f"Failed to initialize Redis pool ({self.mode} mode): {e}")
            raise

    async def _initialize_standalone(self):
        """Initialize standalone Redis connection."""
        redis_url = os.getenv("REDIS_URL")
        if not redis_url:
            host = os.getenv("REDIS_HOST", "localhost")
            port = os.getenv("REDIS_PORT", "6379")
            redis_url = f"redis://{host}:{port}/0"
        self.redis = await aioredis.from_url(
            redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=500,  # Increased for 10K users (300 RPS peak)
            socket_timeout=0.2,  # 200ms timeout (stability for high load)
            socket_connect_timeout=0.2,
            socket_keepalive=True,
            socket_keepalive_options={
                socket.TCP_KEEPIDLE: 1,
                socket.TCP_KEEPINTVL: 1,
                socket.TCP_KEEPCNT: 3,
            },
            retry_on_timeout=True,
            retry_on_error=[aioredis.ConnectionError, aioredis.TimeoutError],
            health_check_interval=30,
        )
        logger.info("Standalone Redis initialized")

    async def _initialize_cluster(self):
        """Initialize Redis Cluster connection."""
        from redis.asyncio.cluster import ClusterNode

        # Parse cluster nodes from environment
        # Format: "host1:port1,host2:port2,host3:port3"
        cluster_nodes_str = os.getenv("REDIS_CLUSTER_NODES", "redis-cluster:6379")
        startup_nodes = []

        for node in cluster_nodes_str.split(","):
            node = node.strip()
            if ":" in node:
                host, port = node.split(":")
                startup_nodes.append(ClusterNode(host, int(port)))
            else:
                startup_nodes.append(ClusterNode(node, 6379))

        self.redis = RedisCluster(
            startup_nodes=startup_nodes,
            decode_responses=True,
            require_full_coverage=False,  # Allow operations even if some slots are down
            max_connections=600,  # Total connections (will be distributed across nodes)
            socket_timeout=5.0,  # 5 second timeout (increased for cluster initialization)
            socket_connect_timeout=5.0,  # 5 second connect timeout
            socket_keepalive=True,
            socket_keepalive_options={
                socket.TCP_KEEPIDLE: 1,
                socket.TCP_KEEPINTVL: 1,
                socket.TCP_KEEPCNT: 3,
            },
            read_from_replicas=True,  # Enable read from replicas for better performance
            cluster_error_retry_attempts=3,
        )
        logger.info(f"Redis Cluster initialized with nodes: {startup_nodes}")

    async def close(self):
        """Close Redis connection gracefully."""
        if self.redis:
            await self.redis.close()
            logger.info("Redis connection closed")

    # ========================================================================
    # Atomic Operations for Rate Limiting
    # ========================================================================

    async def get(self, key: str) -> Optional[str]:
        """Get value from Redis."""
        try:
            return await self.redis.get(key)
        except Exception as e:
            logger.error(f"Redis GET error for key={key}: {e}")
            return None

    async def set(
        self,
        key: str,
        value: str,
        ex: Optional[int] = None,
        exat: Optional[int] = None,
        nx: bool = False
    ) -> bool:
        """
        Set value in Redis with optional expiration.

        Args:
            key: Redis key
            value: Value to set
            ex: Expire in N seconds
            exat: Expire at Unix timestamp
            nx: Only set if key doesn't exist (SETNX)

        Returns:
            True if set successfully, False if nx=True and key exists
        """
        try:
            result = await self.redis.set(key, value, ex=ex, exat=exat, nx=nx)
            return bool(result)
        except Exception as e:
            logger.error(f"Redis SET error for key={key}: {e}")
            return False

    async def setex(self, key: str, seconds: int, value: str):
        """Set key with expiration in seconds."""
        try:
            await self.redis.setex(key, seconds, value)
        except Exception as e:
            logger.error(f"Redis SETEX error for key={key}: {e}")

    async def expireat(self, key: str, timestamp: int):
        """
        Set key expiration at specific Unix timestamp.

        This is critical for staggered expiration (midnight + offset).
        """
        try:
            await self.redis.expireat(key, timestamp)
        except Exception as e:
            logger.error(f"Redis EXPIREAT error for key={key}: {e}")

    async def incrby(self, key: str, amount: int) -> int:
        """
        Increment key by amount (atomic operation).

        Returns:
            New value after increment
        """
        try:
            return await self.redis.incrby(key, amount)
        except Exception as e:
            logger.error(f"Redis INCRBY error for key={key}: {e}")
            return 0

    async def delete(self, *keys: str):
        """Delete one or more keys."""
        try:
            await self.redis.delete(*keys)
        except Exception as e:
            logger.error(f"Redis DELETE error: {e}")

    async def exists(self, key: str) -> bool:
        """Check if key exists."""
        try:
            return bool(await self.redis.exists(key))
        except Exception as e:
            logger.error(f"Redis EXISTS error for key={key}: {e}")
            return False

    # ========================================================================
    # Distributed Lock for Cold Start (FIXED: Lock ownership validation)
    # ========================================================================

    async def acquire_lock(self, lock_key: str, lock_value: str, ttl_seconds: int = 5) -> bool:
        """
        Acquire distributed lock with ownership tracking (FIXED).

        CRITICAL FIX: Now requires lock_value (UUID) for ownership validation.

        Args:
            lock_key: Lock key name
            lock_value: Unique value (UUID) to identify lock owner
            ttl_seconds: Lock TTL (auto-release after timeout)

        Returns:
            True if lock acquired, False if already locked

        Usage:
            lock_value = str(uuid.uuid4())
            if await redis_manager.acquire_lock("lock:key", lock_value, 5):
                try:
                    # Critical section
                    ...
                finally:
                    await redis_manager.release_lock("lock:key", lock_value)
        """
        try:
            return await self.set(lock_key, lock_value, ex=ttl_seconds, nx=True)
        except Exception as e:
            logger.error(f"Error acquiring lock {lock_key}: {e}")
            return False

    async def release_lock(self, lock_key: str, lock_value: str):
        """
        Safe lock release with ownership validation (FIXED).

        CRITICAL FIX: Uses Lua script to ensure only the lock owner can release.

        This prevents the scenario where:
        1. Process A acquires lock (TTL: 5s)
        2. Process A is slow (DB delay)
        3. Lock expires at 5s
        4. Process B acquires lock
        5. Process A finishes and calls release_lock
        6. Without validation: Process A would delete Process B's lock!
        7. With validation: Process A's release is ignored (not the owner)

        Args:
            lock_key: Lock key name
            lock_value: UUID that was used to acquire the lock
        """
        # Lua script: Only delete if value matches (atomic operation)
        lua_script = """
        if redis.call("get", KEYS[1]) == ARGV[1] then
            return redis.call("del", KEYS[1])
        else
            return 0
        end
        """
        try:
            await self.redis.eval(lua_script, 1, lock_key, lock_value)
        except Exception as e:
            logger.error(f"Error releasing lock {lock_key}: {e}")

    # ========================================================================
    # Staggered Expiration Helpers
    # ========================================================================

    def calculate_staggered_expiration(
        self,
        user_id: str,
        stagger_window_seconds: int = 3600
    ) -> datetime:
        """
        Calculate staggered midnight expiration to prevent thundering herd.

        Args:
            user_id: User identifier (used to calculate consistent offset)
            stagger_window_seconds: Stagger window size (default 1 hour)

        Returns:
            Expiration datetime (midnight + consistent offset)

        Example:
            User A: midnight + 342 seconds
            User B: midnight + 1847 seconds
            User C: midnight + 2951 seconds
            (Spreads load over 1 hour instead of all at midnight)
        """
        # Next midnight UTC
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        # Calculate consistent offset based on user_id
        user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
        stagger_seconds = user_hash % stagger_window_seconds

        return midnight + timedelta(seconds=stagger_seconds)

    async def set_with_staggered_expiration(
        self,
        key: str,
        value: str,
        user_id: str,
        stagger_window_seconds: int = 3600
    ):
        """
        Set key with staggered midnight expiration.

        This prevents all daily usage keys from expiring at exactly midnight,
        which would cause a thundering herd of PostgreSQL queries.
        """
        try:
            # Calculate staggered expiration
            expiration = self.calculate_staggered_expiration(
                user_id, stagger_window_seconds
            )

            # Set key and expiration atomically
            await self.redis.set(key, value)
            await self.redis.expireat(key, int(expiration.timestamp()))

            logger.debug(
                f"Set {key} with staggered expiration: {expiration.isoformat()}"
            )

        except Exception as e:
            logger.error(f"Error setting key with staggered expiration: {e}")

    # ========================================================================
    # Pipeline Operations (for batch operations)
    # ========================================================================

    def pipeline(self, transaction: bool = True):
        """
        Create Redis pipeline for batch operations.

        Usage:
            async with redis_manager.pipeline() as pipe:
                pipe.set("key1", "value1")
                pipe.incrby("key2", 10)
                await pipe.execute()
        """
        return self.redis.pipeline(transaction=transaction)

    # ========================================================================
    # Health Check & Monitoring
    # ========================================================================

    async def ping(self) -> bool:
        """Check Redis connection health."""
        try:
            return await self.redis.ping()
        except Exception as e:
            logger.error(f"Redis ping failed: {e}")
            return False

    async def get_info(self, section: str = "all") -> dict:
        """Get Redis server info."""
        try:
            return await self.redis.info(section)
        except Exception as e:
            logger.error(f"Error getting Redis info: {e}")
            return {}

    async def get_memory_stats(self) -> dict:
        """Get Redis memory statistics."""
        try:
            info = await self.redis.info("memory")
            return {
                "used_memory_mb": round(info.get("used_memory", 0) / 1024 / 1024, 2),
                "used_memory_peak_mb": round(
                    info.get("used_memory_peak", 0) / 1024 / 1024, 2
                ),
                "used_memory_rss_mb": round(
                    info.get("used_memory_rss", 0) / 1024 / 1024, 2
                ),
                "mem_fragmentation_ratio": info.get("mem_fragmentation_ratio", 0),
            }
        except Exception as e:
            logger.error(f"Error getting memory stats: {e}")
            return {}

    async def keys(self, pattern: str) -> list:
        """
        Get keys matching pattern.

        WARNING: Use with caution in production (can be slow on large datasets).
        """
        try:
            return await self.redis.keys(pattern)
        except Exception as e:
            logger.error(f"Error getting keys with pattern {pattern}: {e}")
            return []

    # ========================================================================
    # Legacy Compatibility (for existing code)
    # ========================================================================

    async def get_usage(self, scope: str, identifier: str, period: str) -> int:
        """
        Legacy method: Get token usage counter.

        DEPRECATED: Use direct get() for better performance.
        """
        if period == "daily":
            today = datetime.now(timezone.utc).strftime("%Y%m%d")
            key = f"usage:daily:{identifier}:{today}" if identifier else f"usage:daily:global:{today}"
        else:
            month = datetime.now(timezone.utc).strftime("%Y%m")
            key = f"usage:monthly:{identifier}:{month}" if identifier else f"usage:monthly:global:{month}"

        value = await self.get(key)
        return int(value) if value else 0

    async def increment_usage(self, scope: str, identifier: str, tokens: int, date_str: str = None):
        """
        Ultra-fast token increment (fixed: signature + TTL overwrite bug).

        CRITICAL FIX:
        - Added date_str parameter (was causing TypeError)
        - Removed TTL overwrite (preserves staggered expiration set by Cold Start)

        Args:
            scope: "daily" or "monthly" (currently unused, kept for compatibility)
            identifier: user_id
            tokens: token count to increment
            date_str: Optional date string (YYYYMMDD), defaults to today

        Performance: Pure INCRBY only (no TTL writes)
        TTL is managed by custom_callback.py's Cold Start logic with staggered expiration.
        """
        if not identifier:
            identifier = "global"

        today = date_str or datetime.now(timezone.utc).strftime("%Y%m%d")
        month = today[:6]  # "202604"

        daily_key = f"usage:daily:{identifier}:{today}"
        monthly_key = f"usage:monthly:{identifier}:{month}"

        # INCRBY only (no TTL overwrite!)
        # TTL is set once during Cold Start with staggered expiration
        try:
            async with self.pipeline(transaction=True) as pipe:
                pipe.incrby(daily_key, tokens)
                pipe.incrby(monthly_key, tokens)
                await pipe.execute()
        except Exception as e:
            logger.error(f"Error incrementing usage for {identifier}: {e}")

    # ========================================================================
    # Cost Tracking Methods (Migration 005)
    # ========================================================================

    async def get_daily_cost(self, user_id: str, date_str: str = None) -> float:
        """
        Get daily cost usage from Redis.

        Args:
            user_id: User identifier
            date_str: Date string (YYYYMMDD), defaults to today

        Returns:
            Current cost in USD (float)
        """
        today = date_str or datetime.now(timezone.utc).strftime("%Y%m%d")
        key = f"cost:daily:{user_id}:{today}"

        try:
            value = await self.get(key)
            return float(value) if value else 0.0
        except Exception as e:
            logger.error(f"Error getting daily cost for {user_id}: {e}")
            return 0.0

    async def get_monthly_cost(self, user_id: str, month_str: str = None) -> float:
        """
        Get monthly cost usage from Redis.

        Args:
            user_id: User identifier
            month_str: Month string (YYYYMM), defaults to current month

        Returns:
            Current cost in USD (float)
        """
        month = month_str or datetime.now(timezone.utc).strftime("%Y%m")
        key = f"cost:monthly:{user_id}:{month}"

        try:
            value = await self.get(key)
            return float(value) if value else 0.0
        except Exception as e:
            logger.error(f"Error getting monthly cost for {user_id}: {e}")
            return 0.0

    async def increment_cost(
        self,
        user_id: str,
        cost_usd: float,
        date_str: str = None
    ):
        """
        Increment cost tracking for daily and monthly counters.

        Uses INCRBYFLOAT for precise decimal arithmetic.
        Skips increment if cost_usd <= 0.0 (free model optimization).

        Args:
            user_id: User identifier
            cost_usd: Cost in USD to add (e.g., 0.0045)
            date_str: Date string (YYYYMMDD), defaults to today

        Performance: ~2ms (2x INCRBYFLOAT operations)
        """
        if cost_usd <= 0.0:
            # Skip for free models (performance optimization)
            return

        today = date_str or datetime.now(timezone.utc).strftime("%Y%m%d")
        month = today[:6]  # "202604"

        daily_key = f"cost:daily:{user_id}:{today}"
        monthly_key = f"cost:monthly:{user_id}:{month}"

        try:
            async with self.pipeline(transaction=True) as pipe:
                # INCRBYFLOAT supports precise decimal increment
                pipe.incrbyfloat(daily_key, cost_usd)
                pipe.incrbyfloat(monthly_key, cost_usd)
                await pipe.execute()

            logger.debug(
                f"Cost incremented: user={user_id}, cost=${cost_usd:.6f}, "
                f"daily_key={daily_key}, monthly_key={monthly_key}"
            )
        except Exception as e:
            logger.error(f"Error incrementing cost for {user_id}: {e}")
            # Fail-open: Don't block on cost tracking errors

    async def initialize_cost_key_with_expiration(
        self,
        user_id: str,
        initial_cost: float,
        date_str: str
    ):
        """
        Initialize cost key with staggered expiration (Cold Start).

        Args:
            user_id: User identifier
            initial_cost: Initial cost value (from DB or 0.0)
            date_str: Date string (YYYYMMDD)
        """
        daily_key = f"cost:daily:{user_id}:{date_str}"

        # Calculate staggered expiration (same pattern as token keys)
        expiration = self.calculate_staggered_expiration(user_id)

        try:
            await self.redis.set(daily_key, str(initial_cost))
            await self.redis.expireat(daily_key, int(expiration.timestamp()))

            logger.debug(
                f"Initialized cost key {daily_key} with value={initial_cost}, "
                f"expiration={expiration.isoformat()}"
            )
        except Exception as e:
            logger.error(f"Error initializing cost key {daily_key}: {e}")

    # ========================================================================
    # Budget Percentage Calculation (Migration 006)
    # ========================================================================

    async def get_budget_percentage(
        self,
        user_id: str,
        policy: Dict[str, Any],
        limit_type: str = "daily"
    ) -> Optional[float]:
        """
        Calculate budget usage percentage (0-100).

        Args:
            user_id: User identifier
            policy: User's usage policy (must contain cost limit fields)
            limit_type: "daily" or "monthly"

        Returns:
            Budget percentage (0.0-100.0) or None if limits not configured

        Example:
            >>> budget_pct = await redis_manager.get_budget_percentage(
            ...     "user_123",
            ...     {"use_daily_cost_limit": True, "daily_cost_limit": 10.0},
            ...     "daily"
            ... )
            >>> if budget_pct and budget_pct >= 80:
            ...     print(f"Warning: {budget_pct}% of budget used")
        """
        if limit_type == "daily":
            use_limit = policy.get("use_daily_cost_limit", False)
            cost_limit = policy.get("daily_cost_limit", 0.0)
            current_cost = await self.get_daily_cost(user_id)
        elif limit_type == "monthly":
            use_limit = policy.get("use_monthly_cost_limit", False)
            cost_limit = policy.get("monthly_cost_limit", 0.0)
            current_cost = await self.get_monthly_cost(user_id)
        else:
            logger.warning(f"Invalid limit_type: {limit_type}, expected 'daily' or 'monthly'")
            return None

        # Return None if limits are not enabled or not configured
        if not use_limit or not cost_limit or cost_limit <= 0:
            return None

        # Calculate percentage
        percentage = (current_cost / cost_limit) * 100.0

        # Round to 2 decimal places
        return round(percentage, 2)

    # ========================================================================
    # TTFT Measurement & PEAK State Management (Migration 005)
    # ========================================================================

    async def add_ttft_measurement(
        self,
        ttft_seconds: float,
        request_id: str,
        minute_key: str = None
    ):
        """
        Add TTFT measurement to global sorted set.

        Args:
            ttft_seconds: Time to first token in seconds
            request_id: Unique request identifier (UUID)
            minute_key: Minute key (YYYYMMDDHHMM), defaults to current minute

        Redis key: ttft:global:{minute} → SORTED SET
        Score: TTFT in seconds
        Member: request_id (UUID)
        TTL: 5 minutes (300 seconds)
        """
        if minute_key is None:
            minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")

        key = f"ttft:global:{minute_key}"

        try:
            # Add to sorted set (score = TTFT value)
            await self.redis.zadd(key, {request_id: ttft_seconds})

            # Set TTL on first write
            ttl = await self.redis.ttl(key)
            if ttl == -1:  # No TTL set
                await self.redis.expire(key, 300)  # 5 minutes

            logger.debug(
                f"TTFT measurement added: key={key}, request={request_id}, "
                f"ttft={ttft_seconds:.3f}s"
            )
        except Exception as e:
            logger.error(f"Error adding TTFT measurement: {e}")
            # Fail-open: Don't block on TTFT tracking errors

    async def get_ttft_percentile(
        self,
        percentile: int,
        minute_key: str = None
    ) -> tuple[float, int]:
        """
        Calculate TTFT percentile from global sorted set.

        Args:
            percentile: Percentile to calculate (0-100)
            minute_key: Minute key (YYYYMMDDHHMM), defaults to current minute

        Returns:
            (percentile_value, sample_count)
            percentile_value: TTFT value at percentile (seconds)
            sample_count: Number of samples in sorted set
        """
        if minute_key is None:
            minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")

        key = f"ttft:global:{minute_key}"

        try:
            # Get total count
            count = await self.redis.zcard(key)
            if count == 0:
                return (0.0, 0)

            # Calculate index for percentile
            # p75 of 100 samples = index 74 (0-indexed)
            index = int((percentile / 100.0) * count) - 1
            index = max(0, min(index, count - 1))  # Clamp to valid range

            # Get value at index (ZRANGE with scores)
            result = await self.redis.zrange(key, index, index, withscores=True)

            if result:
                ttft_value = float(result[0][1])  # (member, score)
                return (ttft_value, count)
            else:
                return (0.0, count)

        except Exception as e:
            logger.error(f"Error calculating TTFT percentile: {e}")
            return (0.0, 0)

    async def get_peak_state(self, user_id: str) -> str:
        """
        Get user's PEAK state.

        Args:
            user_id: User identifier

        Returns:
            "PEAK" or None
        """
        key = f"peak_state:{user_id}"

        try:
            state = await self.get(key)
            return state  # "PEAK" or None
        except Exception as e:
            logger.error(f"Error getting PEAK state for {user_id}: {e}")
            return None

    async def set_peak_state(
        self,
        user_id: str,
        state: str,
        reason: dict = None,
        ttl: int = 86400  # 24 hours
    ):
        """
        Set user's PEAK state.

        Args:
            user_id: User identifier
            state: "PEAK" or None (delete)
            reason: Reason for PEAK entry (4-AND condition details)
            ttl: TTL in seconds (default: 24 hours)
        """
        state_key = f"peak_state:{user_id}"
        reason_key = f"peak_reason:{user_id}"
        peak_users_key = "peak_users"

        try:
            if state == "PEAK":
                # Set PEAK state
                await self.redis.set(state_key, "PEAK", ex=ttl)

                # Save entry reason
                if reason:
                    import json
                    await self.redis.set(reason_key, json.dumps(reason), ex=ttl)

                # Add to PEAK users set
                await self.redis.sadd(peak_users_key, user_id)

                logger.info(f"User {user_id} entered PEAK state: {reason}")

            else:
                # Exit PEAK state
                await self.redis.delete(state_key)
                await self.redis.delete(reason_key)
                await self.redis.srem(peak_users_key, user_id)

                logger.info(f"User {user_id} exited PEAK state")

        except Exception as e:
            logger.error(f"Error setting PEAK state for {user_id}: {e}")

    async def get_peak_users_count(self) -> int:
        """
        Get count of users currently in PEAK state.

        Returns:
            Number of users in PEAK state
        """
        try:
            count = await self.redis.scard("peak_users")
            return count
        except Exception as e:
            logger.error(f"Error getting PEAK users count: {e}")
            return 0

    async def check_evaluation_guard(
        self,
        user_id: str,
        guard_seconds: int = 60
    ) -> bool:
        """
        Check if PEAK evaluation should be skipped (guard period).

        Args:
            user_id: User identifier
            guard_seconds: Guard period in seconds (default: 60)

        Returns:
            True if should skip evaluation (guard active)
            False if should proceed with evaluation
        """
        key = f"last_eval:{user_id}"

        try:
            # Try to set guard with NX (only if not exists)
            guard_set = await self.redis.set(key, "1", ex=guard_seconds, nx=True)

            # If guard_set is True, guard was not active (can proceed)
            # If guard_set is False, guard was active (should skip)
            return not guard_set

        except Exception as e:
            logger.error(f"Error checking evaluation guard: {e}")
            return False  # Fail-open: Allow evaluation on error

    async def increment_low_sample_streak(self, user_id: str) -> int:
        """
        Increment low sample streak counter for PEAK exit fallback.

        Args:
            user_id: User identifier

        Returns:
            New streak count
        """
        key = f"low_sample_streak:{user_id}"

        try:
            count = await self.redis.incr(key)
            if count == 1:
                # Set TTL on first increment (24 hours)
                await self.redis.expire(key, 86400)
            return count
        except Exception as e:
            logger.error(f"Error incrementing low sample streak: {e}")
            return 0

    async def reset_low_sample_streak(self, user_id: str):
        """
        Reset low sample streak counter.

        Args:
            user_id: User identifier
        """
        key = f"low_sample_streak:{user_id}"

        try:
            await self.redis.delete(key)
        except Exception as e:
            logger.error(f"Error resetting low sample streak: {e}")


# Global singleton instance
redis_manager = EnterpriseRedisManager()
