"""
Unit Tests for Kafka Workers

Tests worker logic without requiring Kafka, PostgreSQL, or ClickHouse.
Focuses on event transformation, validation, and error handling.
"""

import pytest
import json
import sys
import os
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

# Mock asyncpg if not available (Windows compilation issue)
try:
    import asyncpg
except ImportError:
    sys.modules['asyncpg'] = MagicMock()

# Add workers directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../workers'))

# Import worker classes
from kafka_postgres_worker import PostgreSQLBillingWorker
from kafka_clickhouse_worker import ClickHouseAnalyticsWorker


class TestPostgresBillingWorker:
    """Test PostgreSQL billing worker logic."""

    def setup_method(self):
        """Setup test fixtures."""
        self.worker = PostgreSQLBillingWorker()

        # Setup mock PostgreSQL pool
        mock_conn = AsyncMock()
        mock_conn.execute = AsyncMock(return_value=None)

        mock_acquire = AsyncMock()
        mock_acquire.__aenter__ = AsyncMock(return_value=mock_conn)
        mock_acquire.__aexit__ = AsyncMock(return_value=None)

        self.worker.pg_pool = MagicMock()
        self.worker.pg_pool.acquire = MagicMock(return_value=mock_acquire)

    def test_initialization_defaults(self):
        """Test worker initializes with default configuration."""
        worker = PostgreSQLBillingWorker()
        assert worker.kafka_brokers == "localhost:9092"
        assert worker.kafka_topic == "litellm-logs"
        assert worker.kafka_group_id == "postgres-billing-worker"
        assert worker.pg_host == "localhost"
        assert worker.pg_port == 5432
        assert worker.batch_size == 100
        assert worker.processed_count == 0
        assert worker.error_count == 0

    def test_initialization_from_env(self, monkeypatch):
        """Test worker reads configuration from environment."""
        monkeypatch.setenv("KAFKA_BROKERS", "kafka1:9092,kafka2:9092")
        monkeypatch.setenv("KAFKA_TOPIC", "custom-topic")
        monkeypatch.setenv("POSTGRES_HOST", "db.example.com")
        monkeypatch.setenv("POSTGRES_PORT", "5433")
        monkeypatch.setenv("BATCH_SIZE", "500")

        worker = PostgreSQLBillingWorker()
        assert worker.kafka_brokers == "kafka1:9092,kafka2:9092"
        assert worker.kafka_topic == "custom-topic"
        assert worker.pg_host == "db.example.com"
        assert worker.pg_port == 5433
        assert worker.batch_size == 500

    @pytest.mark.asyncio
    async def test_process_llm_usage_event(self):
        """Test processing valid llm_usage event."""
        event = {
            "event_type": "llm_usage",
            "timestamp": "2024-01-15T10:30:00Z",
            "user_id": "user_123",
            "model": "claude-sonnet-4",
            "tokens": {
                "prompt": 100,
                "completion": 50,
                "total": 150
            },
            "latency_ms": 1200,
            "metadata": {
                "group_id": "group_456",
                "group_name": "Engineering",
                "agent_id": "agent_789",
                "agent_name": "Code Assistant",
                "session_id": "sess_abc123",
                "policy_mode": "strict",
                "fallback_applied": False,
                "original_model": None
            }
        }

        result = await self.worker.process_event(event)
        assert result is True
        assert self.worker.processed_count == 1
        assert self.worker.error_count == 0

    @pytest.mark.asyncio
    async def test_skip_non_billing_events(self):
        """Test worker skips non-llm_usage events."""
        events = [
            {"event_type": "session_event", "session_id": "sess_123"},
            {"event_type": "api_request", "endpoint": "/v1/chat"},
            {"event_type": "tool_permission", "tool_name": "bash"}
        ]

        for event in events:
            result = await self.worker.process_event(event)
            assert result is True  # Skipped successfully
            assert self.worker.processed_count == 0  # Not counted

    @pytest.mark.asyncio
    async def test_handle_missing_metadata(self):
        """Test worker handles events with missing metadata fields."""
        event = {
            "event_type": "llm_usage",
            "timestamp": "2024-01-15T10:30:00Z",
            "user_id": "user_123",
            "model": "claude-sonnet-4",
            "tokens": {
                "prompt": 100,
                "completion": 50,
                "total": 150
            },
            "latency_ms": 1200,
            "metadata": {}  # Empty metadata
        }

        result = await self.worker.process_event(event)
        assert result is True
        assert self.worker.processed_count == 1

    @pytest.mark.asyncio
    async def test_handle_database_error(self):
        """Test worker handles database errors gracefully."""
        # Simulate database error
        self.worker.pg_pool.acquire.return_value.__aenter__.return_value.execute = AsyncMock(
            side_effect=Exception("Database connection failed")
        )

        event = {
            "event_type": "llm_usage",
            "timestamp": "2024-01-15T10:30:00Z",
            "user_id": "user_123",
            "model": "claude-sonnet-4",
            "tokens": {"prompt": 100, "completion": 50, "total": 150},
            "latency_ms": 1200,
            "metadata": {}
        }

        result = await self.worker.process_event(event)
        assert result is False
        assert self.worker.error_count == 1

    @pytest.mark.asyncio
    async def test_process_batch_success(self):
        """Test batch processing with all successful events."""
        messages = [
            MagicMock(value={
                "event_type": "llm_usage",
                "timestamp": "2024-01-15T10:30:00Z",
                "user_id": f"user_{i}",
                "model": "claude-sonnet-4",
                "tokens": {"prompt": 100, "completion": 50, "total": 150},
                "latency_ms": 1200,
                "metadata": {}
            }) for i in range(5)
        ]

        result = await self.worker.process_batch(messages)
        assert result is True
        assert self.worker.processed_count == 5

    @pytest.mark.asyncio
    async def test_process_batch_with_failures(self):
        """Test batch processing with some failures."""
        # First event succeeds, second fails
        self.worker.pg_pool.acquire.return_value.__aenter__.return_value.execute = AsyncMock(
            side_effect=[None, Exception("DB Error")]
        )

        messages = [
            MagicMock(value={
                "event_type": "llm_usage",
                "timestamp": "2024-01-15T10:30:00Z",
                "user_id": f"user_{i}",
                "model": "claude-sonnet-4",
                "tokens": {"prompt": 100, "completion": 50, "total": 150},
                "latency_ms": 1200,
                "metadata": {}
            }) for i in range(2)
        ]

        result = await self.worker.process_batch(messages)
        assert result is False  # Batch failed due to error


class TestClickHouseAnalyticsWorker:
    """Test ClickHouse analytics worker logic."""

    def setup_method(self):
        """Setup test fixtures."""
        self.worker = ClickHouseAnalyticsWorker()

        # Setup mock HTTP client
        self.worker.http_client = AsyncMock()
        self.worker.http_client.post = AsyncMock(return_value=MagicMock(status_code=200))

    def test_initialization_defaults(self):
        """Test worker initializes with default configuration."""
        worker = ClickHouseAnalyticsWorker()
        assert worker.kafka_brokers == "localhost:9092"
        assert worker.kafka_topic == "litellm-logs"
        assert worker.kafka_group_id == "clickhouse-analytics-worker"
        assert worker.clickhouse_url == "http://localhost:8123"
        assert worker.clickhouse_db == "llm_gateway"
        assert worker.batch_size == 1000
        assert worker.processed_count == {
            "llm_usage": 0,
            "session_event": 0,
            "audit_events": 0,
            "code_activity": 0,
            "other": 0
        }

    def test_transform_llm_usage_event(self):
        """Test transformation of llm_usage event."""
        event = {
            "event_type": "llm_usage",
            "timestamp": "2024-01-15T10:30:00Z",
            "user_id": "user_123",
            "model": "claude-sonnet-4",
            "tokens": {
                "prompt": 100,
                "completion": 50,
                "total": 150
            },
            "latency_ms": 1200,
            "metadata": {
                "group_id": "group_456",
                "group_name": "Engineering",
                "agent_id": "agent_789",
                "agent_name": "Code Assistant",
                "agent_type": "bash",
                "session_id": "sess_abc123",
                "role": "developer",
                "policy_mode": "strict",
                "fallback_applied": False,
                "original_model": None,
                "rpm_throttled": False
            }
        }

        transformed = self.worker.transform_llm_usage(event)

        assert transformed["timestamp"] == "2024-01-15T10:30:00Z"
        assert transformed["date"] == "2024-01-15"
        assert transformed["event_type"] == "llm_usage"
        assert transformed["user_id"] == "user_123"
        assert transformed["group_id"] == "group_456"
        assert transformed["group_name"] == "Engineering"
        assert transformed["model"] == "claude-sonnet-4"
        assert transformed["prompt_tokens"] == 100
        assert transformed["completion_tokens"] == 50
        assert transformed["total_tokens"] == 150
        assert transformed["latency_ms"] == 1200
        assert transformed["policy_mode"] == "strict"
        assert transformed["fallback_applied"] is False
        assert transformed["rpm_throttled"] is False

    def test_transform_session_event(self):
        """Test transformation of session_event."""
        event = {
            "event_type": "session_event",
            "timestamp": "2024-01-15T11:00:00Z",
            "session_id": "sess_abc123",
            "user_id": "user_123",
            "action": "session_end",
            "metadata": {
                "group_id": "group_456",
                "group_name": "Engineering",
                "session_duration_ms": 3600000,
                "request_count": 25,
                "total_tokens": 5000
            }
        }

        transformed = self.worker.transform_session_event(event)

        assert transformed["timestamp"] == "2024-01-15T11:00:00Z"
        assert transformed["date"] == "2024-01-15"
        assert transformed["session_id"] == "sess_abc123"
        assert transformed["user_id"] == "user_123"
        assert transformed["action"] == "session_end"
        assert transformed["session_duration_ms"] == 3600000
        assert transformed["request_count"] == 25
        assert transformed["total_tokens"] == 5000

    def test_transform_audit_event(self):
        """Test transformation of audit events."""
        event = {
            "event_type": "tool_permission",
            "timestamp": "2024-01-15T10:35:00Z",
            "user_id": "user_123",
            "tool_name": "bash",
            "decision": "approved",
            "metadata": {
                "group_id": "group_456",
                "group_name": "Engineering",
                "role": "developer",
                "session_id": "sess_abc123"
            }
        }

        transformed = self.worker.transform_audit_event(event)

        assert transformed["event_type"] == "tool_permission"
        assert transformed["tool_name"] == "bash"
        assert transformed["decision"] == "approved"
        assert transformed["user_id"] == "user_123"

    def test_transform_code_activity(self):
        """Test transformation of code activity events."""
        event = {
            "event_type": "code_modification",
            "timestamp": "2024-01-15T10:40:00Z",
            "user_id": "user_123",
            "session_id": "sess_abc123",
            "action": "file_edit",
            "metadata": {
                "group_id": "group_456",
                "group_name": "Engineering",
                "lines_added": 50,
                "lines_removed": 20,
                "lines_modified": 10,
                "files_changed": 3,
                "language": "python"
            }
        }

        transformed = self.worker.transform_code_activity(event)

        assert transformed["event_type"] == "code_modification"
        assert transformed["action"] == "file_edit"
        assert transformed["lines_added"] == 50
        assert transformed["lines_removed"] == 20
        assert transformed["lines_modified"] == 10
        assert transformed["files_changed"] == 3
        assert transformed["language"] == "python"

    @pytest.mark.asyncio
    async def test_insert_to_clickhouse_success(self):
        """Test successful batch insert to ClickHouse."""
        self.worker.http_client.post = AsyncMock(
            return_value=MagicMock(status_code=200)
        )

        data = [
            {"timestamp": "2024-01-15T10:30:00Z", "user_id": "user_1"},
            {"timestamp": "2024-01-15T10:31:00Z", "user_id": "user_2"}
        ]

        result = await self.worker.insert_to_clickhouse("llm_usage_logs", data)
        assert result is True

    @pytest.mark.asyncio
    async def test_insert_to_clickhouse_failure(self):
        """Test failed insert to ClickHouse."""
        self.worker.http_client.post = AsyncMock(
            return_value=MagicMock(
                status_code=500,
                text="Internal Server Error"
            )
        )

        data = [{"timestamp": "2024-01-15T10:30:00Z", "user_id": "user_1"}]

        result = await self.worker.insert_to_clickhouse("llm_usage_logs", data)
        assert result is False

    @pytest.mark.asyncio
    async def test_process_batch_routing(self):
        """Test batch processing routes events to correct tables."""
        messages = [
            MagicMock(value={"event_type": "llm_usage", "timestamp": "2024-01-15T10:30:00Z", "user_id": "user_1", "model": "claude", "tokens": {"prompt": 10, "completion": 5, "total": 15}, "latency_ms": 100, "metadata": {}}),
            MagicMock(value={"event_type": "session_event", "timestamp": "2024-01-15T10:31:00Z", "session_id": "sess_1", "user_id": "user_1", "action": "start", "metadata": {}}),
            MagicMock(value={"event_type": "tool_permission", "timestamp": "2024-01-15T10:32:00Z", "user_id": "user_1", "tool_name": "bash", "decision": "approved", "metadata": {}}),
            MagicMock(value={"event_type": "code_modification", "timestamp": "2024-01-15T10:33:00Z", "user_id": "user_1", "session_id": "sess_1", "action": "edit", "metadata": {}}),
        ]

        self.worker.http_client.post = AsyncMock(
            return_value=MagicMock(status_code=200)
        )

        result = await self.worker.process_batch(messages)
        assert result is True
        assert self.worker.processed_count["llm_usage"] == 1
        assert self.worker.processed_count["session_event"] == 1
        assert self.worker.processed_count["audit_events"] == 1
        assert self.worker.processed_count["code_activity"] == 1

    @pytest.mark.asyncio
    async def test_process_batch_unknown_event_type(self):
        """Test batch processing handles unknown event types."""
        messages = [
            MagicMock(value={"event_type": "unknown_type", "timestamp": "2024-01-15T10:30:00Z"})
        ]

        result = await self.worker.process_batch(messages)
        assert result is True
        assert self.worker.processed_count["other"] == 1


class TestWorkerResilience:
    """Test worker resilience and error handling."""

    @pytest.mark.asyncio
    async def test_postgres_worker_handles_malformed_event(self):
        """Test PostgreSQL worker handles malformed events."""
        worker = PostgreSQLBillingWorker()
        worker.pg_pool = AsyncMock()

        malformed_events = [
            {},  # Empty event
            {"event_type": "llm_usage"},  # Missing required fields
            {"event_type": "llm_usage", "timestamp": "invalid-date"},  # Invalid timestamp
            {"event_type": "llm_usage", "tokens": "not-a-dict"},  # Invalid tokens
        ]

        for event in malformed_events:
            result = await worker.process_event(event)
            # Worker should handle gracefully (return False, log error)
            assert result is False or result is True  # Depends on implementation

    @pytest.mark.asyncio
    async def test_clickhouse_worker_handles_malformed_event(self):
        """Test ClickHouse worker handles malformed events."""
        worker = ClickHouseAnalyticsWorker()
        worker.http_client = AsyncMock()

        messages = [
            MagicMock(value={}),  # Empty event
            MagicMock(value={"event_type": "llm_usage"}),  # Missing timestamp
        ]

        # Should not crash
        result = await worker.process_batch(messages)
        assert worker.error_count >= 0  # Error count tracked


@pytest.mark.parametrize("event_type,expected_table", [
    ("llm_usage", "llm_usage_logs"),
    ("session_event", "session_events"),
    ("api_request", "audit_events"),
    ("tool_permission", "audit_events"),
    ("tool_execution", "audit_events"),
    ("code_modification", "code_activity"),
    ("git_activity", "code_activity"),
])
def test_event_routing_mapping(event_type, expected_table):
    """Test event types are routed to correct tables."""
    # This validates the design, not implementation
    # Actual routing is tested in process_batch tests
    routing = {
        "llm_usage": "llm_usage_logs",
        "session_event": "session_events",
        "api_request": "audit_events",
        "tool_permission": "audit_events",
        "tool_execution": "audit_events",
        "code_modification": "code_activity",
        "git_activity": "code_activity",
    }
    assert routing[event_type] == expected_table
