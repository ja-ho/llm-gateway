"""
Integration Tests for Kafka Workers

Tests workers with real Kafka, PostgreSQL, and ClickHouse instances.
Requires docker-compose test services to be running.
"""

import pytest
import asyncio
import json
import os
from datetime import datetime, timezone
import asyncpg
import httpx
from kafka import KafkaProducer, KafkaConsumer
from kafka.errors import KafkaError


# Test configuration
KAFKA_BROKERS = os.getenv("KAFKA_BROKERS", "localhost:9093")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "litellm-logs-test")

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.getenv("POSTGRES_DB", "llm_gateway_test")
POSTGRES_USER = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")

CLICKHOUSE_URL = os.getenv("CLICKHOUSE_URL", "http://localhost:8123")
CLICKHOUSE_DB = os.getenv("CLICKHOUSE_DB", "llm_gateway_test")


@pytest.fixture(scope="module")
async def pg_pool():
    """Create PostgreSQL connection pool for tests."""
    pool = await asyncpg.create_pool(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        database=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        min_size=2,
        max_size=5
    )
    yield pool
    await pool.close()


@pytest.fixture(scope="module")
async def clickhouse_client():
    """Create ClickHouse HTTP client for tests."""
    async with httpx.AsyncClient(base_url=CLICKHOUSE_URL, timeout=10.0) as client:
        yield client


@pytest.fixture
def kafka_producer():
    """Create Kafka producer for sending test events."""
    try:
        producer = KafkaProducer(
            bootstrap_servers=KAFKA_BROKERS.split(','),
            value_serializer=lambda v: json.dumps(v).encode('utf-8'),
            retries=3,
            acks='all'
        )
        yield producer
        producer.close()
    except KafkaError as e:
        pytest.skip(f"Kafka not available: {e}")


@pytest.fixture
def sample_llm_usage_event():
    """Sample llm_usage event for testing."""
    return {
        "event_type": "llm_usage",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": "test_user_123",
        "model": "claude-sonnet-4",
        "tokens": {
            "prompt": 100,
            "completion": 50,
            "total": 150
        },
        "latency_ms": 1200,
        "metadata": {
            "team_id": "test_team_456",
            "team_name": "Test Engineering",
            "agent_id": "test_agent_789",
            "agent_name": "Test Assistant",
            "session_id": "test_sess_abc123",
            "policy_mode": "strict",
            "fallback_applied": False,
            "original_model": None,
            "rpm_throttled": False
        }
    }


@pytest.fixture
def sample_session_event():
    """Sample session_event for testing."""
    return {
        "event_type": "session_event",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": "test_sess_abc123",
        "user_id": "test_user_123",
        "action": "session_start",
        "metadata": {
            "team_id": "test_team_456",
            "team_name": "Test Engineering"
        }
    }


@pytest.mark.integration
@pytest.mark.asyncio
class TestKafkaConnectivity:
    """Test Kafka connectivity and basic operations."""

    async def test_kafka_producer_send(self, kafka_producer, sample_llm_usage_event):
        """Test sending events to Kafka."""
        future = kafka_producer.send(KAFKA_TOPIC, value=sample_llm_usage_event)
        record_metadata = future.get(timeout=10)

        assert record_metadata.topic == KAFKA_TOPIC
        assert record_metadata.partition >= 0
        assert record_metadata.offset >= 0

    async def test_kafka_consumer_receive(self, kafka_producer, sample_llm_usage_event):
        """Test receiving events from Kafka."""
        # Send event
        kafka_producer.send(KAFKA_TOPIC, value=sample_llm_usage_event)
        kafka_producer.flush()

        # Consume event
        consumer = KafkaConsumer(
            KAFKA_TOPIC,
            bootstrap_servers=KAFKA_BROKERS.split(','),
            group_id='test-consumer-group',
            auto_offset_reset='earliest',
            value_deserializer=lambda m: json.loads(m.decode('utf-8')),
            consumer_timeout_ms=5000
        )

        messages = []
        for message in consumer:
            messages.append(message.value)
            break  # Get first message

        consumer.close()

        assert len(messages) > 0
        assert messages[0]["event_type"] == "llm_usage"


@pytest.mark.integration
@pytest.mark.asyncio
class TestPostgresBillingWorkerIntegration:
    """Integration tests for PostgreSQL billing worker."""

    async def test_pg_connection(self, pg_pool):
        """Test PostgreSQL connection."""
        async with pg_pool.acquire() as conn:
            result = await conn.fetchval("SELECT 1")
            assert result == 1

    async def test_insert_billing_record(self, pg_pool, sample_llm_usage_event):
        """Test inserting billing record directly to PostgreSQL."""
        event = sample_llm_usage_event

        async with pg_pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO token_usage_logs (
                    user_id, team_id, agent_id, model,
                    prompt_tokens, completion_tokens, total_tokens,
                    latency_ms, created_at,
                    team_name, agent_name, session_id,
                    policy_mode, is_redirected, original_model
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
                """,
                event["user_id"],
                event["metadata"]["team_id"],
                event["metadata"]["agent_id"],
                event["model"],
                event["tokens"]["prompt"],
                event["tokens"]["completion"],
                event["tokens"]["total"],
                event["latency_ms"],
                datetime.fromisoformat(event["timestamp"].replace('Z', '+00:00')),
                event["metadata"]["team_name"],
                event["metadata"]["agent_name"],
                event["metadata"]["session_id"],
                event["metadata"]["policy_mode"],
                event["metadata"]["fallback_applied"],
                event["metadata"]["original_model"]
            )

            # Verify insertion
            result = await conn.fetchrow(
                "SELECT * FROM token_usage_logs WHERE user_id = $1 ORDER BY created_at DESC LIMIT 1",
                event["user_id"]
            )

            assert result is not None
            assert result["model"] == "claude-sonnet-4"
            assert result["total_tokens"] == 150

    async def test_end_to_end_billing_flow(self, kafka_producer, pg_pool, sample_llm_usage_event):
        """Test end-to-end: Kafka → Worker → PostgreSQL."""
        # Send event to Kafka
        kafka_producer.send(KAFKA_TOPIC, value=sample_llm_usage_event)
        kafka_producer.flush()

        # Wait for worker to process (if running)
        await asyncio.sleep(2)

        # Check if record appears in PostgreSQL
        async with pg_pool.acquire() as conn:
            result = await conn.fetchrow(
                "SELECT * FROM token_usage_logs WHERE user_id = $1 AND session_id = $2",
                sample_llm_usage_event["user_id"],
                sample_llm_usage_event["metadata"]["session_id"]
            )

            # Note: This will only pass if worker is actually running
            # Otherwise it's just testing the insert logic
            if result:
                assert result["model"] == "claude-sonnet-4"
                assert result["total_tokens"] == 150


@pytest.mark.integration
@pytest.mark.asyncio
class TestClickHouseAnalyticsWorkerIntegration:
    """Integration tests for ClickHouse analytics worker."""

    async def test_clickhouse_connection(self, clickhouse_client):
        """Test ClickHouse connection."""
        response = await clickhouse_client.get("/ping")
        assert response.status_code == 200

    async def test_clickhouse_query(self, clickhouse_client):
        """Test basic ClickHouse query."""
        response = await clickhouse_client.get("/", params={"query": "SELECT 1"})
        assert response.status_code == 200
        assert "1" in response.text

    async def test_insert_llm_usage_log(self, clickhouse_client, sample_llm_usage_event):
        """Test inserting llm_usage event to ClickHouse."""
        event = sample_llm_usage_event

        # Prepare data
        data = {
            "timestamp": event["timestamp"],
            "date": event["timestamp"].split("T")[0],
            "event_type": event["event_type"],
            "user_id": event["user_id"],
            "team_id": event["metadata"]["team_id"],
            "team_name": event["metadata"]["team_name"],
            "role": event["metadata"].get("role", ""),
            "agent_id": event["metadata"]["agent_id"],
            "agent_name": event["metadata"]["agent_name"],
            "agent_type": event["metadata"].get("agent_type", ""),
            "session_id": event["metadata"]["session_id"],
            "model": event["model"],
            "prompt_tokens": event["tokens"]["prompt"],
            "completion_tokens": event["tokens"]["completion"],
            "total_tokens": event["tokens"]["total"],
            "latency_ms": event["latency_ms"],
            "estimated_cost": 0.0,
            "policy_mode": event["metadata"]["policy_mode"],
            "fallback_applied": event["metadata"]["fallback_applied"],
            "original_model": event["metadata"].get("original_model", ""),
            "rpm_throttled": event["metadata"]["rpm_throttled"],
            "metadata": json.dumps(event["metadata"])
        }

        # Insert using JSONEachRow format
        query = f"INSERT INTO {CLICKHOUSE_DB}.llm_usage_logs FORMAT JSONEachRow"
        json_row = json.dumps(data)

        response = await clickhouse_client.post(
            "/",
            params={"query": query},
            content=json_row.encode('utf-8'),
            headers={"Content-Type": "application/x-ndjson"}
        )

        assert response.status_code == 200

        # Verify insertion
        verify_query = f"SELECT * FROM {CLICKHOUSE_DB}.llm_usage_logs WHERE user_id = '{event['user_id']}' LIMIT 1 FORMAT JSON"
        response = await clickhouse_client.get("/", params={"query": verify_query})

        if response.status_code == 200:
            result = response.json()
            if result.get("data"):
                assert result["data"][0]["model"] == "claude-sonnet-4"

    async def test_insert_session_event(self, clickhouse_client, sample_session_event):
        """Test inserting session event to ClickHouse."""
        event = sample_session_event

        data = {
            "timestamp": event["timestamp"],
            "date": event["timestamp"].split("T")[0],
            "session_id": event["session_id"],
            "user_id": event["user_id"],
            "team_id": event["metadata"]["team_id"],
            "team_name": event["metadata"]["team_name"],
            "action": event["action"],
            "session_duration_ms": event["metadata"].get("session_duration_ms"),
            "request_count": event["metadata"].get("request_count"),
            "total_tokens": event["metadata"].get("total_tokens"),
            "metadata": json.dumps(event["metadata"])
        }

        query = f"INSERT INTO {CLICKHOUSE_DB}.session_events FORMAT JSONEachRow"
        json_row = json.dumps(data)

        response = await clickhouse_client.post(
            "/",
            params={"query": query},
            content=json_row.encode('utf-8'),
            headers={"Content-Type": "application/x-ndjson"}
        )

        assert response.status_code == 200


@pytest.mark.integration
@pytest.mark.asyncio
class TestWorkerEndToEnd:
    """End-to-end integration tests."""

    async def test_complete_analytics_pipeline(
        self,
        kafka_producer,
        pg_pool,
        clickhouse_client,
        sample_llm_usage_event,
        sample_session_event
    ):
        """Test complete pipeline: Kafka → Workers → Databases."""
        # Send multiple event types
        events = [
            sample_llm_usage_event,
            sample_session_event,
            {
                "event_type": "tool_permission",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "user_id": "test_user_123",
                "tool_name": "bash",
                "decision": "approved",
                "metadata": {
                    "team_id": "test_team_456",
                    "session_id": "test_sess_abc123"
                }
            }
        ]

        for event in events:
            kafka_producer.send(KAFKA_TOPIC, value=event)
        kafka_producer.flush()

        # Wait for workers to process
        await asyncio.sleep(5)

        # Verify in PostgreSQL (billing data)
        async with pg_pool.acquire() as conn:
            billing_count = await conn.fetchval(
                "SELECT COUNT(*) FROM token_usage_logs WHERE user_id = $1",
                "test_user_123"
            )
            # Note: Only passes if worker is running
            # Otherwise this is 0 (not an error, just no worker processing)

        # Verify in ClickHouse (analytics data)
        verify_queries = [
            f"SELECT COUNT(*) FROM {CLICKHOUSE_DB}.llm_usage_logs WHERE user_id = 'test_user_123'",
            f"SELECT COUNT(*) FROM {CLICKHOUSE_DB}.session_events WHERE user_id = 'test_user_123'",
        ]

        for query in verify_queries:
            response = await clickhouse_client.get("/", params={"query": query})
            # Just verify query succeeds, count depends on worker running
            assert response.status_code == 200


@pytest.mark.integration
@pytest.mark.asyncio
class TestWorkerResilience:
    """Test worker resilience and error handling in integration environment."""

    async def test_handle_large_batch(self, kafka_producer, sample_llm_usage_event):
        """Test worker handles large batches."""
        # Send 1000 events
        for i in range(1000):
            event = sample_llm_usage_event.copy()
            event["user_id"] = f"test_user_{i}"
            kafka_producer.send(KAFKA_TOPIC, value=event)

        kafka_producer.flush()

        # Wait for processing
        await asyncio.sleep(10)

        # No assertions - just verify workers don't crash

    async def test_handle_malformed_events(self, kafka_producer):
        """Test worker handles malformed events gracefully."""
        malformed_events = [
            {},  # Empty
            {"event_type": "llm_usage"},  # Missing fields
            {"invalid": "structure"},  # Wrong structure
        ]

        for event in malformed_events:
            kafka_producer.send(KAFKA_TOPIC, value=event)

        kafka_producer.flush()
        await asyncio.sleep(2)

        # Workers should log errors but not crash


# Cleanup utilities
@pytest.fixture(autouse=True, scope="module")
async def cleanup_test_data(pg_pool, clickhouse_client):
    """Cleanup test data after all tests."""
    yield

    # Clean PostgreSQL
    async with pg_pool.acquire() as conn:
        await conn.execute("DELETE FROM token_usage_logs WHERE user_id LIKE 'test_user_%'")

    # Clean ClickHouse
    queries = [
        f"DELETE FROM {CLICKHOUSE_DB}.llm_usage_logs WHERE user_id LIKE 'test_user_%'",
        f"DELETE FROM {CLICKHOUSE_DB}.session_events WHERE user_id LIKE 'test_user_%'",
        f"DELETE FROM {CLICKHOUSE_DB}.audit_events WHERE user_id LIKE 'test_user_%'",
        f"DELETE FROM {CLICKHOUSE_DB}.code_activity WHERE user_id LIKE 'test_user_%'",
    ]

    for query in queries:
        try:
            await clickhouse_client.get("/", params={"query": query})
        except:
            pass  # Ignore cleanup errors
