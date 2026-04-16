"""
Kafka → PostgreSQL Billing Worker

Consumes LLM usage events from Kafka and stores billing metadata in PostgreSQL.
This worker handles the async path for token usage logging.

Architecture:
    LiteLLM → Vector → Kafka → [THIS WORKER] → PostgreSQL (token_usage_logs)
"""

import asyncio
import json
import logging
import os
import signal
from datetime import datetime, timezone
from typing import Dict, Any, Optional
import asyncpg

from kafka import KafkaConsumer
from kafka.errors import KafkaError

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class PostgreSQLBillingWorker:
    """
    Kafka consumer that writes LLM usage events to PostgreSQL.

    Processes events from 'litellm-logs' topic and stores:
    - Token usage
    - Cost information
    - Request metadata
    - Team/Agent attribution
    """

    def __init__(self):
        self.kafka_brokers = os.getenv("KAFKA_BROKERS", "localhost:9092")
        self.kafka_topic = os.getenv("KAFKA_TOPIC", "litellm-logs")
        self.kafka_group_id = os.getenv("KAFKA_GROUP_ID", "postgres-billing-worker")

        self.pg_host = os.getenv("POSTGRES_HOST", "localhost")
        self.pg_port = int(os.getenv("POSTGRES_PORT", "5432"))
        self.pg_db = os.getenv("POSTGRES_DB", "llm_gateway")
        self.pg_user = os.getenv("POSTGRES_USER", "postgres")
        self.pg_password = os.getenv("POSTGRES_PASSWORD", "")

        self.consumer: Optional[KafkaConsumer] = None
        self.pg_pool: Optional[asyncpg.Pool] = None
        self.running = False

        # Metrics
        self.processed_count = 0
        self.error_count = 0
        self.batch_size = int(os.getenv("BATCH_SIZE", "100"))

    async def initialize(self):
        """Initialize Kafka consumer and PostgreSQL connection pool."""
        logger.info("Initializing PostgreSQL Billing Worker...")

        # Initialize PostgreSQL pool
        try:
            self.pg_pool = await asyncpg.create_pool(
                host=self.pg_host,
                port=self.pg_port,
                database=self.pg_db,
                user=self.pg_user,
                password=self.pg_password,
                min_size=5,
                max_size=20,
                command_timeout=10.0
            )
            logger.info(f"PostgreSQL pool initialized: {self.pg_host}:{self.pg_port}/{self.pg_db}")
        except Exception as e:
            logger.error(f"Failed to initialize PostgreSQL pool: {e}")
            raise

        # Initialize Kafka consumer
        try:
            self.consumer = KafkaConsumer(
                self.kafka_topic,
                bootstrap_servers=self.kafka_brokers.split(','),
                group_id=self.kafka_group_id,
                auto_offset_reset='earliest',
                enable_auto_commit=False,  # Manual commit for reliability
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
        logger.info("PostgreSQL Billing Worker initialized successfully")

    async def process_event(self, event: Dict[str, Any]) -> bool:
        """
        Process a single LLM usage event and insert into PostgreSQL.

        Args:
            event: Event from Kafka (JSON deserialized)

        Returns:
            True if successful, False otherwise
        """
        try:
            event_type = event.get("event_type")

            # Only process LLM usage events (billing-relevant)
            if event_type != "llm_usage":
                return True  # Skip non-billing events

            # Extract billing data
            timestamp = event.get("timestamp", datetime.now(timezone.utc).isoformat())
            user_id = event.get("user_id")
            model = event.get("model", "")

            tokens = event.get("tokens", {})
            prompt_tokens = tokens.get("prompt", 0)
            completion_tokens = tokens.get("completion", 0)
            total_tokens = tokens.get("total", 0)

            latency_ms = event.get("latency_ms", 0)

            metadata = event.get("metadata", {})
            group_id = metadata.get("group_id")
            group_name = metadata.get("group_name")
            agent_id = metadata.get("agent_id")
            agent_name = metadata.get("agent_name")
            session_id = metadata.get("session_id")

            # Policy tracking
            policy_mode = metadata.get("policy_mode")
            fallback_applied = metadata.get("fallback_applied", False)
            original_model = metadata.get("original_model")

            # Insert into PostgreSQL
            async with self.pg_pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO token_usage_logs (
                        user_id, group_id, agent_id, model,
                        prompt_tokens, completion_tokens, total_tokens,
                        latency_ms, created_at,
                        group_name, agent_name, session_id,
                        policy_mode, is_redirected, original_model
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
                    """,
                    user_id,
                    group_id,
                    agent_id,
                    model,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    latency_ms,
                    datetime.fromisoformat(timestamp.replace('Z', '+00:00')),
                    group_name,
                    agent_name,
                    session_id,
                    policy_mode,
                    fallback_applied,
                    original_model,
                    timeout=5.0
                )

            self.processed_count += 1

            if self.processed_count % 100 == 0:
                logger.info(f"Processed {self.processed_count} events (errors: {self.error_count})")

            return True

        except Exception as e:
            self.error_count += 1
            logger.error(f"Error processing event: {e}", exc_info=True)
            logger.debug(f"Failed event: {event}")
            return False

    async def process_batch(self, messages):
        """Process a batch of messages concurrently."""
        tasks = [self.process_event(msg.value) for msg in messages]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        success_count = sum(1 for r in results if r is True)
        return success_count == len(results)

    async def run(self):
        """Main consumer loop."""
        logger.info("Starting PostgreSQL Billing Worker...")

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

                    # Commit offset only if all messages processed successfully
                    if success:
                        self.consumer.commit()
                    else:
                        logger.warning(f"Batch processing had errors, not committing offset")

        except KeyboardInterrupt:
            logger.info("Received shutdown signal")
        except Exception as e:
            logger.error(f"Worker error: {e}", exc_info=True)
        finally:
            await self.shutdown()

    async def shutdown(self):
        """Graceful shutdown."""
        logger.info("Shutting down PostgreSQL Billing Worker...")
        self.running = False

        if self.consumer:
            self.consumer.close()
            logger.info("Kafka consumer closed")

        if self.pg_pool:
            await self.pg_pool.close()
            logger.info("PostgreSQL pool closed")

        logger.info(f"Final stats: Processed={self.processed_count}, Errors={self.error_count}")


async def main():
    """Main entry point."""
    worker = PostgreSQLBillingWorker()

    # Setup signal handlers for graceful shutdown
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(worker.shutdown()))

    await worker.initialize()
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
