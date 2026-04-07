"""
Pytest configuration and shared fixtures for LLM Gateway tests.
"""

import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncGenerator, Dict, Any
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

# Add project root to Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


# ============================================================================
# Session-level fixtures
# ============================================================================

@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def project_root_path() -> Path:
    """Return project root path."""
    return project_root


# ============================================================================
# Mock services
# ============================================================================

@pytest.fixture
def mock_redis():
    """Mock Redis client."""
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock(return_value=True)
    redis_mock.setex = AsyncMock(return_value=True)
    redis_mock.incr = AsyncMock(return_value=1)
    redis_mock.expire = AsyncMock(return_value=True)
    redis_mock.delete = AsyncMock(return_value=1)
    redis_mock.exists = AsyncMock(return_value=0)
    redis_mock.ttl = AsyncMock(return_value=-1)
    return redis_mock


@pytest.fixture
def mock_postgres():
    """Mock PostgreSQL connection."""
    async def mock_fetch(query: str, *args):
        """Mock fetch method."""
        if "SELECT * FROM users" in query:
            return [{
                "user_id": "user-123",
                "email": "test@example.com",
                "role": "user",
                "daily_token_limit": 1000000,
                "rate_limit_rpm": 100,
            }]
        elif "SELECT * FROM teams" in query:
            return [{
                "team_id": "team-123",
                "name": "Test Team",
                "daily_token_limit": 5000000,
                "rate_limit_rpm": 500,
            }]
        return []

    async def mock_fetchrow(query: str, *args):
        """Mock fetchrow method."""
        rows = await mock_fetch(query, *args)
        return rows[0] if rows else None

    async def mock_execute(query: str, *args):
        """Mock execute method."""
        return "INSERT 0 1"

    pg_mock = AsyncMock()
    pg_mock.fetch = mock_fetch
    pg_mock.fetchrow = mock_fetchrow
    pg_mock.execute = mock_execute
    return pg_mock


@pytest.fixture
def mock_kafka_producer():
    """Mock Kafka producer."""
    producer_mock = MagicMock()
    producer_mock.send = MagicMock(return_value=MagicMock())
    producer_mock.flush = MagicMock()
    producer_mock.close = MagicMock()
    return producer_mock


# ============================================================================
# Test data fixtures
# ============================================================================

@pytest.fixture
def sample_user() -> Dict[str, Any]:
    """Sample user data."""
    return {
        "user_id": "user-123",
        "email": "test@example.com",
        "role": "user",
        "team_id": "team-123",
        "daily_token_limit": 1000000,
        "rate_limit_rpm": 100,
        "rate_limit_mode": "BLOCK",
        "created_at": datetime.now(timezone.utc),
    }


@pytest.fixture
def sample_team() -> Dict[str, Any]:
    """Sample team data."""
    return {
        "team_id": "team-123",
        "name": "Test Team",
        "description": "Test team for unit tests",
        "daily_token_limit": 5000000,
        "rate_limit_rpm": 500,
        "rate_limit_mode": "BLOCK",
        "allowed_models": ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"],
        "allowed_routes": ["/chat/completions"],
        "created_at": datetime.now(timezone.utc),
    }


@pytest.fixture
def sample_agent() -> Dict[str, Any]:
    """Sample agent data."""
    return {
        "agent_id": "agent-456",
        "name": "Test Agent",
        "description": "Test coding agent",
        "team_id": "team-123",
        "daily_token_limit": 2000000,
        "rate_limit_rpm": 200,
        "rate_limit_mode": "FALLBACK",
        "allowed_models": ["claude-3-5-sonnet-20241022"],
        "created_at": datetime.now(timezone.utc),
    }


@pytest.fixture
def sample_api_key() -> str:
    """Sample API key."""
    return "sk-test-1234567890abcdef"


@pytest.fixture
def sample_jwt_token() -> str:
    """Sample JWT token (mock, not real signature)."""
    return "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoidXNlci0xMjMiLCJlbWFpbCI6InRlc3RAZXhhbXBsZS5jb20iLCJyb2xlIjoidXNlciIsImV4cCI6OTk5OTk5OTk5OX0.mock_signature"


@pytest.fixture
def sample_policy() -> Dict[str, Any]:
    """Sample policy data."""
    return {
        "daily_token_limit": 1000000,
        "rate_limit_rpm": 100,
        "rate_limit_mode": "BLOCK",
        "allowed_models": ["claude-3-5-sonnet-20241022"],
        "allowed_routes": ["/chat/completions"],
    }


@pytest.fixture
def sample_time_based_schedule() -> Dict[str, Any]:
    """Sample time-based policy schedule."""
    return {
        "9-18": {
            "rate_limit_mode": "FALLBACK",
            "fallback_model": "claude-3-haiku-20240307",
            "allowed_models": ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"],
        },
        "0-9,18-24": {
            "rate_limit_mode": "BLOCK",
            "allowed_models": ["claude-3-haiku-20240307"],
        }
    }


@pytest.fixture
def sample_usage_log() -> Dict[str, Any]:
    """Sample usage log data."""
    return {
        "timestamp": datetime.now(timezone.utc),
        "user_id": "user-123",
        "team_id": "team-123",
        "agent_id": "agent-456",
        "model": "claude-3-5-sonnet-20241022",
        "prompt_tokens": 1500,
        "completion_tokens": 500,
        "total_tokens": 2000,
        "latency_ms": 1500,
        "status": "success",
    }


# ============================================================================
# Environment fixtures
# ============================================================================

@pytest.fixture
def test_env_vars(monkeypatch):
    """Set test environment variables."""
    env_vars = {
        "REDIS_HOST": "localhost",
        "REDIS_PORT": "6379",
        "DATABASE_URL": "postgresql://postgres:password@localhost:5432/llm_gateway",
        "JWT_SECRET_KEY": "test-secret-key-for-testing-only",
        "LITELLM_MASTER_KEY": "test-master-key",
        "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/TEST/TEST/TEST",
    }

    for key, value in env_vars.items():
        monkeypatch.setenv(key, value)

    return env_vars


@pytest.fixture
def mock_datetime_now(monkeypatch):
    """Mock datetime.now() to return fixed time."""
    fixed_time = datetime(2026, 4, 7, 12, 0, 0, tzinfo=timezone.utc)

    class MockDateTime:
        @classmethod
        def now(cls, tz=None):
            return fixed_time

        @classmethod
        def utcnow(cls):
            return fixed_time

    monkeypatch.setattr("datetime.datetime", MockDateTime)
    return fixed_time


# ============================================================================
# FastAPI test client fixtures
# ============================================================================

@pytest.fixture
def auth_service_client():
    """FastAPI test client for auth_service."""
    try:
        from auth_service.app import app
        client = TestClient(app)
        return client
    except ImportError:
        pytest.skip("auth_service not available")


# ============================================================================
# Helper fixtures
# ============================================================================

@pytest.fixture
def assert_called_with_timeout():
    """Helper to assert mock was called within timeout."""
    def _assert(mock_obj, *args, timeout=1.0, **kwargs):
        import time
        start = time.time()
        while time.time() - start < timeout:
            try:
                mock_obj.assert_called_with(*args, **kwargs)
                return True
            except AssertionError:
                time.sleep(0.1)
        mock_obj.assert_called_with(*args, **kwargs)

    return _assert


@pytest.fixture
def mock_httpx_client():
    """Mock httpx.AsyncClient for API calls."""
    async def mock_post(*args, **kwargs):
        response_mock = MagicMock()
        response_mock.status_code = 200
        response_mock.json = MagicMock(return_value={"status": "success"})
        response_mock.text = "success"
        return response_mock

    async def mock_get(*args, **kwargs):
        response_mock = MagicMock()
        response_mock.status_code = 200
        response_mock.json = MagicMock(return_value={"status": "success"})
        response_mock.text = "success"
        return response_mock

    client_mock = AsyncMock()
    client_mock.post = mock_post
    client_mock.get = mock_get
    client_mock.__aenter__ = AsyncMock(return_value=client_mock)
    client_mock.__aexit__ = AsyncMock()

    return client_mock
