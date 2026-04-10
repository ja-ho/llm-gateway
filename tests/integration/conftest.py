"""
Integration test fixtures - Docker-based service management.

통합 테스트용 fixture들 - Docker 서비스 관리
"""

import pytest
import asyncio
import httpx
import subprocess
import time
import asyncpg
import redis.asyncio as aioredis
from pathlib import Path

# Test configuration
TEST_POSTGRES_HOST = "localhost"
TEST_POSTGRES_PORT = 5433
TEST_POSTGRES_USER = "test_user"
TEST_POSTGRES_PASSWORD = "test_password"
TEST_POSTGRES_DB = "llm_gateway_test"

TEST_REDIS_HOST = "localhost"
TEST_REDIS_PORT = 6380

TEST_LITELLM_URL = "http://localhost:4001"
TEST_AUTH_SERVICE_URL = "http://localhost:8001"


@pytest.fixture(scope="session")
def docker_compose_file():
    """Return path to test docker-compose file."""
    return Path(__file__).parent.parent.parent / "docker-compose.test.yml"


@pytest.fixture(scope="session")
def docker_services_minimal(docker_compose_file):
    """
    Start minimal Docker services (PostgreSQL + Redis only).

    Use this for tests that only need database/cache.
    Fast startup (~5 seconds).
    """
    # Start services
    print("\n🚀 Starting test services (PostgreSQL + Redis)...")
    subprocess.run(
        ["docker-compose", "-f", str(docker_compose_file), "up", "-d", "postgres-test", "redis-test"],
        check=True,
        capture_output=True
    )

    # Wait for services to be healthy (check healthcheck status)
    print("\n⏳ Waiting for services to be healthy...")
    max_wait = 30
    start = time.time()

    while time.time() - start < max_wait:
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=llm-gateway-postgres-test", "--filter", "health=healthy", "--format", "{{.Names}}"],
            capture_output=True,
            text=True
        )
        postgres_healthy = "postgres-test" in result.stdout

        result = subprocess.run(
            ["docker", "ps", "--filter", "name=llm-gateway-redis-test", "--filter", "health=healthy", "--format", "{{.Names}}"],
            capture_output=True,
            text=True
        )
        redis_healthy = "redis-test" in result.stdout

        if postgres_healthy and redis_healthy:
            print("\n✅ Minimal services are ready (PostgreSQL + Redis)")
            break

        time.sleep(1)
    else:
        raise RuntimeError("Services failed to become healthy within 30 seconds")

    yield

    # Cleanup - stop and remove services
    print("\n🧹 Stopping test services...")
    subprocess.run(
        ["docker-compose", "-f", str(docker_compose_file), "down", "-v"],
        check=False,  # Don't fail if already stopped
        capture_output=True
    )
    print("✅ Test services cleaned up")


@pytest.fixture(scope="session")
def docker_services_full(docker_compose_file):
    """
    Start full Docker services (PostgreSQL + Redis + LiteLLM + Auth Service).

    Use this for full integration tests.
    Slower startup (~30-60 seconds).
    """
    # Start all services with 'full' profile
    subprocess.run(
        ["docker-compose", "-f", str(docker_compose_file), "--profile", "full", "up", "-d"],
        check=True,
        capture_output=True
    )

    # Wait for services to be healthy
    max_wait = 120
    start = time.time()

    print("\n⏳ Starting full services (this may take 30-60 seconds)...")

    while time.time() - start < max_wait:
        result = subprocess.run(
            ["docker-compose", "-f", str(docker_compose_file), "ps", "--format", "json"],
            capture_output=True,
            text=True
        )

        # Check health of all services
        if result.stdout and result.stdout.count("healthy") >= 4:  # All 4 services healthy
            print("\n✅ Full services are ready")
            break

        time.sleep(2)
    else:
        raise RuntimeError("Services failed to start within timeout")

    yield

    # Cleanup
    subprocess.run(
        ["docker-compose", "-f", str(docker_compose_file), "--profile", "full", "down", "-v"],
        check=True,
        capture_output=True
    )
    print("\n🧹 Full services stopped and cleaned up")


@pytest.fixture
async def postgres_pool(docker_services_minimal):
    """
    PostgreSQL connection pool for integration tests.

    Automatically creates and closes pool.
    """
    pool = await asyncpg.create_pool(
        host=TEST_POSTGRES_HOST,
        port=TEST_POSTGRES_PORT,
        user=TEST_POSTGRES_USER,
        password=TEST_POSTGRES_PASSWORD,
        database=TEST_POSTGRES_DB,
        min_size=2,
        max_size=5,
    )

    yield pool

    await pool.close()


@pytest.fixture
async def redis_client(docker_services_minimal):
    """
    Redis client for integration tests.

    Automatically connects and closes.
    Flushes database before each test for isolation.
    """
    client = aioredis.Redis(
        host=TEST_REDIS_HOST,
        port=TEST_REDIS_PORT,
        decode_responses=True
    )

    # Flush database for test isolation
    await client.flushdb()

    yield client

    # Cleanup
    await client.flushdb()
    await client.aclose()


@pytest.fixture
async def httpx_client():
    """
    Async HTTP client for API testing.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        yield client


@pytest.fixture
async def litellm_client(docker_services_full, httpx_client):
    """
    HTTP client configured for LiteLLM proxy.

    Waits for LiteLLM to be ready.
    """
    # Wait for LiteLLM to be ready
    max_retries = 30
    for i in range(max_retries):
        try:
            response = await httpx_client.get(f"{TEST_LITELLM_URL}/health/liveliness")
            if response.status_code == 200:
                print(f"\n✅ LiteLLM is ready")
                break
        except Exception:
            if i == max_retries - 1:
                raise RuntimeError("LiteLLM failed to become ready")
            time.sleep(1)

    yield httpx_client


@pytest.fixture
async def auth_service_client(docker_services_full, httpx_client):
    """
    HTTP client configured for Auth Service.

    Waits for Auth Service to be ready.
    """
    # Wait for Auth Service to be ready
    max_retries = 30
    for i in range(max_retries):
        try:
            response = await httpx_client.get(f"{TEST_AUTH_SERVICE_URL}/health")
            if response.status_code == 200:
                print(f"\n✅ Auth Service is ready")
                break
        except Exception:
            if i == max_retries - 1:
                raise RuntimeError("Auth Service failed to become ready")
            time.sleep(1)

    yield httpx_client


@pytest.fixture
async def test_user_data():
    """
    Sample test user data.
    """
    return {
        "user_id": "test-user-001",
        "email": "test@example.com",
        "name": "Test User",
        "role": "user",
        "team_id": "test-team-001",
    }


@pytest.fixture
async def test_team_data():
    """
    Sample test team data.
    """
    return {
        "team_id": "test-team-001",
        "name": "Test Team",
        "daily_token_limit": 1000000,
        "rate_limit_mode": "BLOCK",
        "allowed_models": ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"],
    }


@pytest.fixture
async def cleanup_test_data(postgres_pool, redis_client):
    """
    Cleanup test data after each test.

    Use as a finalizer to ensure clean state.
    """
    yield

    # Cleanup PostgreSQL (use actual column names)
    async with postgres_pool.acquire() as conn:
        await conn.execute("DELETE FROM users WHERE email LIKE 'test%' OR email LIKE '%test%'")
        await conn.execute("DELETE FROM teams WHERE team_name LIKE 'Test%'")

    # Cleanup Redis
    await redis_client.flushdb()


# Helper functions for tests
def get_postgres_url():
    """Get PostgreSQL connection URL for tests."""
    return f"postgresql://{TEST_POSTGRES_USER}:{TEST_POSTGRES_PASSWORD}@{TEST_POSTGRES_HOST}:{TEST_POSTGRES_PORT}/{TEST_POSTGRES_DB}"


def get_redis_url():
    """Get Redis connection URL for tests."""
    return f"redis://{TEST_REDIS_HOST}:{TEST_REDIS_PORT}"
