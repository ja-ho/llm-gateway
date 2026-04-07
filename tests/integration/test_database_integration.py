"""
Database integration tests - Real PostgreSQL + Redis.

실제 데이터베이스를 사용한 통합 테스트
"""

import pytest
import asyncpg
from datetime import datetime, timezone


@pytest.mark.integration
@pytest.mark.asyncio
class TestPostgreSQLIntegration:
    """Test PostgreSQL database operations."""

    async def test_database_connection(self, postgres_pool):
        """Test basic database connectivity."""
        async with postgres_pool.acquire() as conn:
            result = await conn.fetchval("SELECT 1")
            assert result == 1

    async def test_users_table_exists(self, postgres_pool):
        """Test that users table exists and has correct schema."""
        async with postgres_pool.acquire() as conn:
            # Check table exists
            exists = await conn.fetchval("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables
                    WHERE table_name = 'users'
                )
            """)
            assert exists is True

            # Check columns
            columns = await conn.fetch("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_name = 'users'
            """)

            column_names = [col['column_name'] for col in columns]
            assert 'id' in column_names
            assert 'email' in column_names
            assert 'role' in column_names

    async def test_create_and_retrieve_user(self, postgres_pool, test_user_data, cleanup_test_data):
        """Test creating and retrieving a user."""
        async with postgres_pool.acquire() as conn:
            # Create user (api_key_hash is required)
            user_id = await conn.fetchval("""
                INSERT INTO users (email, name, role, api_key_hash)
                VALUES ($1, $2, $3, $4)
                RETURNING id
            """,
                test_user_data['email'],
                test_user_data['name'],
                test_user_data['role'],
                'test-hash-' + test_user_data['user_id']
            )

            # Retrieve user
            user = await conn.fetchrow("""
                SELECT * FROM users WHERE id = $1
            """, user_id)

            assert user is not None
            assert user['email'] == test_user_data['email']
            assert user['role'] == test_user_data['role']

    async def test_update_user(self, postgres_pool, test_user_data, cleanup_test_data):
        """Test updating user data."""
        async with postgres_pool.acquire() as conn:
            # Create user
            user_id = await conn.fetchval("""
                INSERT INTO users (email, name, role, api_key_hash)
                VALUES ($1, $2, $3, $4)
                RETURNING id
            """,
                test_user_data['email'],
                test_user_data['name'],
                'user',
                'test-hash-update'
            )

            # Update role to sys_admin (valid role)
            await conn.execute("""
                UPDATE users SET role = $1 WHERE id = $2
            """, 'sys_admin', user_id)

            # Verify update
            user = await conn.fetchrow("""
                SELECT role FROM users WHERE id = $1
            """, user_id)

            assert user['role'] == 'sys_admin'

    async def test_teams_table_operations(self, postgres_pool, test_team_data, cleanup_test_data):
        """Test team table operations."""
        async with postgres_pool.acquire() as conn:
            # Create team
            team_id = await conn.fetchval("""
                INSERT INTO teams (team_name, description)
                VALUES ($1, $2)
                RETURNING id
            """,
                test_team_data['name'],
                'Test team description'
            )

            # Retrieve team
            team = await conn.fetchrow("""
                SELECT * FROM teams WHERE id = $1
            """, team_id)

            assert team is not None
            assert team['team_name'] == test_team_data['name']
            assert team['is_active'] is True

    async def test_transaction_rollback(self, postgres_pool, test_user_data):
        """Test transaction rollback."""
        test_email = f"rollback-{test_user_data['email']}"

        async with postgres_pool.acquire() as conn:
            # Start transaction
            try:
                async with conn.transaction():
                    await conn.execute("""
                        INSERT INTO users (email, name, role, api_key_hash)
                        VALUES ($1, $2, $3, $4)
                    """,
                        test_email,
                        test_user_data['name'],
                        test_user_data['role'],
                        'test-hash-rollback'
                    )

                    # Manually rollback by raising exception
                    raise Exception("Intentional rollback")
            except Exception:
                pass  # Transaction rolled back

            # Verify user was NOT created
            user = await conn.fetchrow("""
                SELECT * FROM users WHERE email = $1
            """, test_email)

            assert user is None


@pytest.mark.integration
@pytest.mark.asyncio
class TestRedisIntegration:
    """Test Redis cache operations."""

    async def test_redis_connection(self, redis_client):
        """Test basic Redis connectivity."""
        result = await redis_client.ping()
        assert result is True

    async def test_set_and_get(self, redis_client):
        """Test basic SET and GET operations."""
        await redis_client.set("test-key", "test-value")
        value = await redis_client.get("test-key")
        assert value == "test-value"

    async def test_expiration(self, redis_client):
        """Test key expiration."""
        await redis_client.setex("temp-key", 1, "temp-value")

        # Key should exist immediately
        value = await redis_client.get("temp-key")
        assert value == "temp-value"

        # Wait for expiration (2 seconds to be safe)
        import asyncio
        await asyncio.sleep(2)

        # Key should be gone
        value = await redis_client.get("temp-key")
        assert value is None

    async def test_increment_counter(self, redis_client):
        """Test INCR operation for counters."""
        # Increment non-existent key
        value = await redis_client.incr("test-counter")
        assert value == 1

        # Increment again
        value = await redis_client.incr("test-counter")
        assert value == 2

        # Increment by 10
        value = await redis_client.incrby("test-counter", 10)
        assert value == 12

    async def test_hash_operations(self, redis_client):
        """Test hash (HSET/HGET) operations."""
        # Set hash fields
        await redis_client.hset("test-hash", "field1", "value1")
        await redis_client.hset("test-hash", "field2", "value2")

        # Get individual field
        value = await redis_client.hget("test-hash", "field1")
        assert value == "value1"

        # Get all fields
        data = await redis_client.hgetall("test-hash")
        assert data["field1"] == "value1"
        assert data["field2"] == "value2"

    async def test_list_operations(self, redis_client):
        """Test list (LPUSH/RPUSH/LRANGE) operations."""
        # Push items
        await redis_client.rpush("test-list", "item1")
        await redis_client.rpush("test-list", "item2")
        await redis_client.rpush("test-list", "item3")

        # Get list length
        length = await redis_client.llen("test-list")
        assert length == 3

        # Get all items
        items = await redis_client.lrange("test-list", 0, -1)
        assert items == ["item1", "item2", "item3"]

    async def test_pipeline(self, redis_client):
        """Test Redis pipeline for batching."""
        async with redis_client.pipeline() as pipe:
            pipe.set("key1", "value1")
            pipe.set("key2", "value2")
            pipe.set("key3", "value3")
            await pipe.execute()

        # Verify all keys were set
        value1 = await redis_client.get("key1")
        value2 = await redis_client.get("key2")
        value3 = await redis_client.get("key3")

        assert value1 == "value1"
        assert value2 == "value2"
        assert value3 == "value3"


@pytest.mark.integration
@pytest.mark.asyncio
class TestRateLimitingIntegration:
    """Test rate limiting using real Redis."""

    async def test_daily_token_usage_tracking(self, redis_client, test_user_data):
        """Test daily token usage counter in Redis."""
        user_id = test_user_data['user_id']
        date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
        usage_key = f"usage:daily:{user_id}:{date_str}"

        # Simulate token usage
        await redis_client.incr(usage_key, 1000)  # 1K tokens
        await redis_client.incr(usage_key, 2000)  # 2K tokens
        await redis_client.incr(usage_key, 3000)  # 3K tokens

        # Check total usage
        total_usage = await redis_client.get(usage_key)
        assert int(total_usage) == 6000

    async def test_rpm_counter(self, redis_client, test_user_data):
        """Test RPM (requests per minute) counter."""
        user_id = test_user_data['user_id']
        minute_window = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
        rpm_key = f"rpm:{user_id}:{minute_window}"

        # Simulate requests
        for _ in range(10):
            await redis_client.incr(rpm_key)

        # Check count
        count = await redis_client.get(rpm_key)
        assert int(count) == 10

    async def test_policy_cache(self, redis_client, test_user_data):
        """Test caching user policy in Redis."""
        import json

        user_id = test_user_data['user_id']
        policy_key = f"policy:user:{user_id}"

        policy = {
            "daily_token_limit": 1000000,
            "rate_limit_mode": "BLOCK",
            "rpm_limit": 12
        }

        # Cache policy (5 minute TTL)
        await redis_client.setex(policy_key, 300, json.dumps(policy))

        # Retrieve policy
        cached_policy = await redis_client.get(policy_key)
        assert cached_policy is not None

        parsed_policy = json.loads(cached_policy)
        assert parsed_policy["daily_token_limit"] == 1000000

    async def test_staggered_ttl(self, redis_client):
        """Test staggered TTL for multiple users."""
        import hashlib

        def calculate_ttl(user_id: str) -> int:
            """Calculate staggered TTL."""
            hash_value = int(hashlib.md5(user_id.encode()).hexdigest()[:8], 16)
            offset = hash_value % 3600
            return 86400 + offset  # 24h + offset

        # Set keys with staggered TTL for 3 users
        for i in range(3):
            user_id = f"test-user-{i:03d}"
            ttl = calculate_ttl(user_id)
            usage_key = f"usage:daily:{user_id}:20260407"

            await redis_client.setex(usage_key, ttl, "1000")

        # Verify TTLs are different
        ttl1 = await redis_client.ttl("usage:daily:test-user-000:20260407")
        ttl2 = await redis_client.ttl("usage:daily:test-user-001:20260407")
        ttl3 = await redis_client.ttl("usage:daily:test-user-002:20260407")

        # All should be different
        assert ttl1 != ttl2
        assert ttl2 != ttl3
        assert ttl1 != ttl3

        # All should be in valid range (24h to 25h)
        assert 86400 <= ttl1 <= 90000
        assert 86400 <= ttl2 <= 90000
        assert 86400 <= ttl3 <= 90000


## Summary
print("\n" + "="*60)
print("DATABASE INTEGRATION TEST COVERAGE")
print("="*60)
print("✅ PostgreSQL connectivity and schema validation")
print("✅ User/Team CRUD operations")
print("✅ Transaction rollback")
print("✅ Redis basic operations (GET/SET/INCR/HASH/LIST)")
print("✅ Redis expiration and TTL")
print("✅ Rate limiting counters (daily tokens, RPM)")
print("✅ Policy caching")
print("✅ Staggered TTL (thundering herd prevention)")
print("="*60 + "\n")
