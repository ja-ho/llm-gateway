"""
Kafka → ClickHouse Analytics Worker

Consumes all analytics events from Kafka and stores in ClickHouse for analytics.
Handles multiple event types and routes to appropriate tables.

Architecture:
    LiteLLM → Vector → Kafka → [THIS WORKER] → ClickHouse (analytics tables)
"""

import asyncio
import json
import logging
import os
import signal
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
import httpx

from kafka import KafkaConsumer
from kafka.errors import KafkaError

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class ClickHouseAnalyticsWorker:
    """
    Kafka consumer that writes analytics events to ClickHouse.

    Processes multiple event types:
    - llm_usage → llm_usage_logs
    - session_event → session_events
    - api_request, tool_permission, tool_execution → audit_events
    - code_modification, git_activity → code_activity
    """

    def __init__(self):
        self.kafka_brokers = os.getenv("KAFKA_BROKERS", "localhost:9092")
        self.kafka_topic = os.getenv("KAFKA_TOPIC", "litellm-logs")
        self.kafka_group_id = os.getenv("KAFKA_GROUP_ID", "clickhouse-analytics-worker")

        self.clickhouse_url = os.getenv("CLICKHOUSE_URL", "http://localhost:8123")
        self.clickhouse_db = os.getenv("CLICKHOUSE_DB", "llm_gateway")
        self.clickhouse_user = os.getenv("CLICKHOUSE_USER", "default")
        self.clickhouse_password = os.getenv("CLICKHOUSE_PASSWORD", "")

        self.consumer: Optional[KafkaConsumer] = None
        self.http_client: Optional[httpx.AsyncClient] = None
        self.running = False

        # Metrics
        self.processed_count = {
            "llm_usage": 0,
            "session_event": 0,
            "audit_events": 0,
            "code_activity": 0,
            "other": 0
        }
        self.error_count = 0
        self.batch_size = int(os.getenv("BATCH_SIZE", "1000"))

    async def initialize(self):
        """Initialize Kafka consumer and ClickHouse HTTP client."""
        logger.info("Initializing ClickHouse Analytics Worker...")

        # Initialize HTTP client for ClickHouse
        self.http_client = httpx.AsyncClient(
            base_url=self.clickhouse_url,
            timeout=30.0,
            params={"user": self.clickhouse_user, "password": self.clickhouse_password}
        )

        # Test ClickHouse connection
        try:
            response = await self.http_client.get("/ping")
            if response.status_code == 200:
                logger.info(f"ClickHouse connection successful: {self.clickhouse_url}")
            else:
                raise Exception(f"ClickHouse ping failed: {response.status_code}")
        except Exception as e:
            logger.error(f"Failed to connect to ClickHouse: {e}")
            raise

        # Initialize Kafka consumer
        try:
            self.consumer = KafkaConsumer(
                self.kafka_topic,
                bootstrap_servers=self.kafka_brokers.split(','),
                group_id=self.kafka_group_id,
                auto_offset_reset='earliest',
                enable_auto_commit=False,
                value_deserializer=lambda m: json.loads(m.decode('utf-8')),
                max_poll_records=self.batch_size,
                session_timeout_ms=30000,
                heartbeat_interval_ms=10000,
            )
            logger.info(f"Kafka consumer initialized: {self.kafka_brokers} → {self.kafka_topic}")
        except KafkaError as e:
            logger.error(f"Failed to initialize Kafka consumer: {e}")
            raise

        self.running = True
        logger.info("ClickHouse Analytics Worker initialized successfully")

    async def insert_to_clickhouse(self, table: str, data: List[Dict[str, Any]]) -> bool:
        """
        Batch insert data to ClickHouse using JSONEachRow format.

        Args:
            table: Target table name
            data: List of records to insert

        Returns:
            True if successful, False otherwise
        """
        if not data:
            return True

        try:
            # Prepare JSONEachRow format (one JSON object per line)
            json_rows = '\n'.join(json.dumps(row) for row in data)

            # Execute INSERT query
            query = f"INSERT INTO {self.clickhouse_db}.{table} FORMAT JSONEachRow"
            response = await self.http_client.post(
                "/",
                params={"query": query},
                content=json_rows.encode('utf-8'),
                headers={"Content-Type": "application/x-ndjson"}
            )

            if response.status_code == 200:
                logger.debug(f"Inserted {len(data)} rows into {table}")
                return True
            else:
                logger.error(f"ClickHouse insert failed: {response.status_code} - {response.text}")
                return False

        except Exception as e:
            logger.error(f"Error inserting to ClickHouse {table}: {e}", exc_info=True)
            return False

    def transform_llm_usage(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Transform llm_usage event for ClickHouse."""
        metadata = event.get("metadata", {})

        # Token fields are already flattened by Vector (not in nested object)
        # Vector transforms: .tokens.prompt -> .prompt_tokens, then deletes .tokens
        # So we read directly from event, not from tokens object
        prompt_tokens = event.get("prompt_tokens", 0)
        completion_tokens = event.get("completion_tokens", 0)
        total_tokens = event.get("total_tokens", 0)

        # Fallback: If Vector didn't flatten (old data or direct Kafka), try nested object
        if total_tokens == 0 and "tokens" in event:
            tokens = event.get("tokens", {})
            prompt_tokens = tokens.get("prompt", 0)
            completion_tokens = tokens.get("completion", 0)
            total_tokens = tokens.get("total", 0)

        return {
            "timestamp": event.get("timestamp"),
            "date": event.get("timestamp", "").split("T")[0] if event.get("timestamp") else "",
            "event_type": event.get("event_type"),
            "user_id": event.get("user_id", ""),
            "group_id": metadata.get("group_id", ""),
            "group_name": metadata.get("group_name", ""),
            "role": metadata.get("role", ""),
            "agent_id": metadata.get("agent_id", ""),
            "agent_name": metadata.get("agent_name", ""),
            "agent_type": metadata.get("agent_type", ""),
            "session_id": metadata.get("session_id", ""),
            "model": event.get("model", ""),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "latency_ms": event.get("latency_ms", 0),
            "estimated_cost": event.get("estimated_cost", 0.0),  # Vector calculates this
            "policy_mode": metadata.get("policy_mode", ""),
            "fallback_applied": metadata.get("fallback_applied", False),
            "original_model": metadata.get("original_model", ""),
            "rpm_throttled": metadata.get("rpm_throttled", False),
            "metadata": json.dumps(metadata)
        }

    def transform_session_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Transform session_event for ClickHouse."""
        metadata = event.get("metadata", {})

        return {
            "timestamp": event.get("timestamp"),
            "date": event.get("timestamp", "").split("T")[0] if event.get("timestamp") else "",
            "session_id": event.get("session_id", ""),
            "user_id": event.get("user_id", ""),
            "group_id": metadata.get("group_id", ""),
            "group_name": metadata.get("group_name", ""),
            "action": event.get("action", ""),
            "session_duration_ms": metadata.get("session_duration_ms"),
            "request_count": metadata.get("request_count"),
            "total_tokens": metadata.get("total_tokens"),
            "metadata": json.dumps(metadata)
        }

    def transform_audit_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Transform audit events (api_request, tool_*) for ClickHouse."""
        metadata = event.get("metadata", {})

        return {
            "timestamp": event.get("timestamp"),
            "date": event.get("timestamp", "").split("T")[0] if event.get("timestamp") else "",
            "event_type": event.get("event_type"),
            "user_id": event.get("user_id", ""),
            "group_id": metadata.get("group_id", ""),
            "group_name": metadata.get("group_name", ""),
            "role": metadata.get("role", ""),
            "session_id": metadata.get("session_id", ""),
            "tool_name": event.get("tool_name", ""),
            "decision": event.get("decision", ""),
            "status": event.get("status", ""),
            "endpoint": event.get("endpoint", ""),
            "method": event.get("method", ""),
            "status_code": event.get("status_code"),
            "latency_ms": event.get("latency_ms", 0),
            "prompt_length_chars": metadata.get("prompt_length_chars"),
            "prompt_message_count": metadata.get("prompt_message_count"),
            "response_length_chars": metadata.get("response_length_chars"),
            "user_agent": metadata.get("user_agent", ""),
            "ip_address": metadata.get("ip_address", ""),
            "metadata": json.dumps(metadata)
        }

    def transform_code_activity(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Transform code activity events for ClickHouse."""
        metadata = event.get("metadata", {})

        return {
            "timestamp": event.get("timestamp"),
            "date": event.get("timestamp", "").split("T")[0] if event.get("timestamp") else "",
            "user_id": event.get("user_id", ""),
            "group_id": metadata.get("group_id", ""),
            "group_name": metadata.get("group_name", ""),
            "session_id": event.get("session_id", ""),
            "event_type": event.get("event_type"),
            "action": event.get("action", ""),
            "lines_added": metadata.get("lines_added", 0),
            "lines_removed": metadata.get("lines_removed", 0),
            "lines_modified": metadata.get("lines_modified", 0),
            "files_changed": metadata.get("files_changed", 0),
            "language": metadata.get("language", ""),
            "commit_hash": metadata.get("commit_hash", ""),
            "pr_number": metadata.get("pr_number"),
            "repository": metadata.get("repository", ""),
            "metadata": json.dumps(metadata)
        }

    async def process_batch(self, messages) -> bool:
        """
        Process a batch of messages and route to appropriate ClickHouse tables.

        Args:
            messages: List of Kafka messages

        Returns:
            True if all inserts successful
        """
        # Group events by type
        llm_usage_events = []
        session_events = []
        audit_events = []
        code_activity_events = []

        for msg in messages:
            try:
                event = msg.value
                event_type = event.get("event_type")

                if event_type == "llm_usage":
                    llm_usage_events.append(self.transform_llm_usage(event))
                elif event_type == "session_event":
                    session_events.append(self.transform_session_event(event))
                elif event_type in ("api_request", "tool_permission", "tool_execution"):
                    audit_events.append(self.transform_audit_event(event))
                elif event_type in ("code_modification", "git_activity"):
                    code_activity_events.append(self.transform_code_activity(event))
                else:
                    logger.warning(f"Unknown event type: {event_type}")
                    self.processed_count["other"] += 1

            except Exception as e:
                logger.error(f"Error transforming event: {e}", exc_info=True)
                self.error_count += 1

        # Batch insert to ClickHouse
        success = True

        if llm_usage_events:
            result = await self.insert_to_clickhouse("llm_usage_logs", llm_usage_events)
            success = success and result
            self.processed_count["llm_usage"] += len(llm_usage_events)

        if session_events:
            result = await self.insert_to_clickhouse("session_events", session_events)
            success = success and result
            self.processed_count["session_event"] += len(session_events)

        if audit_events:
            result = await self.insert_to_clickhouse("audit_events", audit_events)
            success = success and result
            self.processed_count["audit_events"] += len(audit_events)

        if code_activity_events:
            result = await self.insert_to_clickhouse("code_activity", code_activity_events)
            success = success and result
            self.processed_count["code_activity"] += len(code_activity_events)

        # Log metrics periodically
        total_processed = sum(self.processed_count.values())
        if total_processed % 1000 == 0:
            logger.info(f"Processed: {self.processed_count} (errors: {self.error_count})")

        return success

    async def run(self):
        """Main consumer loop."""
        logger.info("Starting ClickHouse Analytics Worker...")

        try:
            while self.running:
                # Poll messages from Kafka
                messages = self.consumer.poll(timeout_ms=1000, max_records=self.batch_size)

                if not messages:
                    continue

                # Process all messages from all partitions
                for topic_partition, records in messages.items():
                    logger.debug(f"Processing {len(records)} records from {topic_partition}")

                    # Process batch
                    success = await self.process_batch(records)

                    # Commit offset
                    if success:
                        self.consumer.commit()
                    else:
                        logger.warning("Batch had errors, not committing offset")

        except KeyboardInterrupt:
            logger.info("Received shutdown signal")
        except Exception as e:
            logger.error(f"Worker error: {e}", exc_info=True)
        finally:
            await self.shutdown()

    async def shutdown(self):
        """Graceful shutdown."""
        logger.info("Shutting down ClickHouse Analytics Worker...")
        self.running = False

        if self.consumer:
            self.consumer.close()
            logger.info("Kafka consumer closed")

        if self.http_client:
            await self.http_client.aclose()
            logger.info("HTTP client closed")

        logger.info(f"Final stats: {self.processed_count}, Errors={self.error_count}")


async def main():
    """Main entry point."""
    worker = ClickHouseAnalyticsWorker()

    # Setup signal handlers
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(worker.shutdown()))

    await worker.initialize()
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
