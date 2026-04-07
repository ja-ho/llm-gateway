#!/usr/bin/env python3
"""
Batch Worker for LLM Usage Logs

Consumes logs from Kafka and writes to:
1. Elasticsearch - Full logs with prompts (for analysis)
2. PostgreSQL - Metadata only (for billing)

Architecture:
    LiteLLM → stdout
    Vector → Kafka
    Batch Worker → Elasticsearch + PostgreSQL

Usage:
    python batch_worker.py
"""

import asyncio
import json
import logging
import os
import signal
import sys
from datetime import datetime
from typing import Dict, List, Any

from kafka import KafkaConsumer
from elasticsearch import Elasticsearch, helpers
import asyncpg

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("batch_worker")

# Environment variables
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "llm-kafka-kafka-bootstrap:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "litellm-logs")
KAFKA_GROUP_ID = os.getenv("KAFKA_GROUP_ID", "batch-worker")

ELASTICSEARCH_URL = os.getenv("ELASTICSEARCH_URL", "http://elasticsearch-http:9200")
ELASTICSEARCH_INDEX = os.getenv("ELASTICSEARCH_INDEX", "litellm-logs")

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "postgres")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.getenv("POSTGRES_DB", "llm_gateway")
POSTGRES_USER = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")

BATCH_SIZE = int(os.getenv("BATCH_SIZE", "100"))  # Bulk insert batch size
COMMIT_INTERVAL = int(os.getenv("COMMIT_INTERVAL", "10"))  # Kafka commit interval (seconds)


class BatchWorker:
    """
    Batch worker for consuming Kafka logs and writing to Elasticsearch + PostgreSQL
    """

    def __init__(self):
        self.running = True
        self.consumer = None
        self.es_client = None
        self.pg_pool = None

        # Batch buffers
        self.es_buffer: List[Dict[str, Any]] = []
        self.pg_buffer: List[Dict[str, Any]] = []

    async def initialize(self):
        """Initialize connections to Kafka, Elasticsearch, and PostgreSQL"""
        logger.info("Initializing Batch Worker...")

        # Kafka Consumer
        logger.info(f"Connecting to Kafka: {KAFKA_BOOTSTRAP_SERVERS}")
        self.consumer = KafkaConsumer(
            KAFKA_TOPIC,
            bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS.split(","),
            group_id=KAFKA_GROUP_ID,
            auto_offset_reset="earliest",  # Start from beginning if no offset
            enable_auto_commit=False,  # Manual commit for better control
            value_deserializer=lambda m: json.loads(m.decode("utf-8")),
            consumer_timeout_ms=1000,  # Timeout for graceful shutdown
        )
        logger.info(f"Kafka consumer connected to topic: {KAFKA_TOPIC}")

        # Elasticsearch Client
        logger.info(f"Connecting to Elasticsearch: {ELASTICSEARCH_URL}")
        self.es_client = Elasticsearch(
            [ELASTICSEARCH_URL],
            request_timeout=30,
            max_retries=3,
            retry_on_timeout=True,
        )
        if not self.es_client.ping():
            raise ConnectionError("Failed to connect to Elasticsearch")
        logger.info("Elasticsearch client connected")

        # PostgreSQL Connection Pool
        logger.info(f"Connecting to PostgreSQL: {POSTGRES_HOST}:{POSTGRES_PORT}")
        self.pg_pool = await asyncpg.create_pool(
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            database=POSTGRES_DB,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD,
            min_size=5,
            max_size=20,
            command_timeout=10,
        )
        logger.info("PostgreSQL connection pool created")

        logger.info("Batch Worker initialized successfully")

    async def shutdown(self):
        """Gracefully shutdown all connections"""
        logger.info("Shutting down Batch Worker...")

        # Flush remaining buffers
        if self.es_buffer or self.pg_buffer:
            logger.info("Flushing remaining buffers...")
            await self.flush_buffers()

        # Close Kafka consumer
        if self.consumer:
            self.consumer.close()
            logger.info("Kafka consumer closed")

        # Close Elasticsearch client
        if self.es_client:
            self.es_client.close()
            logger.info("Elasticsearch client closed")

        # Close PostgreSQL pool
        if self.pg_pool:
            await self.pg_pool.close()
            logger.info("PostgreSQL pool closed")

        logger.info("Batch Worker shutdown complete")

    async def run(self):
        """Main processing loop"""
        logger.info("Starting message processing loop...")
        last_commit_time = asyncio.get_event_loop().time()

        try:
            for message in self.consumer:
                if not self.running:
                    break

                # Process message
                try:
                    log_entry = message.value
                    await self.process_log(log_entry)

                except Exception as e:
                    logger.error(f"Error processing message: {e}", exc_info=True)
                    continue

                # Flush buffers when batch size reached
                if len(self.es_buffer) >= BATCH_SIZE or len(self.pg_buffer) >= BATCH_SIZE:
                    await self.flush_buffers()

                # Commit offset periodically
                current_time = asyncio.get_event_loop().time()
                if current_time - last_commit_time >= COMMIT_INTERVAL:
                    self.consumer.commit()
                    last_commit_time = current_time
                    logger.debug(f"Kafka offset committed")

        except KeyboardInterrupt:
            logger.info("Received interrupt signal, shutting down...")
            self.running = False

        finally:
            await self.shutdown()

    async def process_log(self, log_entry: Dict[str, Any]):
        """
        Process a single log entry

        Args:
            log_entry: Log data from Kafka
        """
        # Add to Elasticsearch buffer (full log with prompts)
        es_doc = {
            "_index": ELASTICSEARCH_INDEX,
            "_source": log_entry,
        }
        self.es_buffer.append(es_doc)

        # Add to PostgreSQL buffer (metadata only for billing)
        pg_row = self.extract_billing_metadata(log_entry)
        if pg_row:
            self.pg_buffer.append(pg_row)

        logger.debug(f"Processed log: user={log_entry.get('user_id')}, model={log_entry.get('model')}")

    def extract_billing_metadata(self, log_entry: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract billing metadata from full log entry

        Args:
            log_entry: Full log entry

        Returns:
            dict: Billing metadata for PostgreSQL
        """
        try:
            return {
                "user_id": log_entry.get("user_id"),
                "timestamp": log_entry.get("timestamp"),
                "model": log_entry.get("model"),
                "tokens_prompt": log_entry.get("tokens", {}).get("prompt", 0),
                "tokens_completion": log_entry.get("tokens", {}).get("completion", 0),
                "tokens_total": log_entry.get("tokens", {}).get("total", 0),
                "latency_ms": log_entry.get("latency_ms", 0),
                "policy_mode": log_entry.get("metadata", {}).get("policy_mode"),
                "fallback_applied": log_entry.get("metadata", {}).get("fallback_applied", False),
                "rpm_throttled": log_entry.get("metadata", {}).get("rpm_throttled", False),
            }
        except Exception as e:
            logger.error(f"Error extracting billing metadata: {e}")
            return None

    async def flush_buffers(self):
        """Flush both Elasticsearch and PostgreSQL buffers"""
        try:
            # Flush Elasticsearch buffer
            if self.es_buffer:
                await self.flush_elasticsearch()

            # Flush PostgreSQL buffer
            if self.pg_buffer:
                await self.flush_postgresql()

        except Exception as e:
            logger.error(f"Error flushing buffers: {e}", exc_info=True)

    async def flush_elasticsearch(self):
        """Bulk insert to Elasticsearch"""
        if not self.es_buffer:
            return

        try:
            success, errors = helpers.bulk(
                self.es_client,
                self.es_buffer,
                raise_on_error=False,
                raise_on_exception=False,
            )

            if errors:
                logger.warning(f"Elasticsearch bulk insert had {len(errors)} errors")

            logger.info(f"Flushed {success} documents to Elasticsearch")
            self.es_buffer.clear()

        except Exception as e:
            logger.error(f"Error flushing to Elasticsearch: {e}", exc_info=True)

    async def flush_postgresql(self):
        """Bulk insert to PostgreSQL"""
        if not self.pg_buffer:
            return

        try:
            async with self.pg_pool.acquire() as conn:
                # Insert into token_usage_logs table
                await conn.executemany(
                    """
                    INSERT INTO token_usage_logs (
                        user_id, created_at, model,
                        prompt_tokens, completion_tokens, total_tokens,
                        latency_ms, policy_mode, is_redirected, is_throttled
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    ON CONFLICT DO NOTHING
                    """,
                    [
                        (
                            row["user_id"],
                            row["timestamp"],
                            row["model"],
                            row["tokens_prompt"],
                            row["tokens_completion"],
                            row["tokens_total"],
                            row["latency_ms"],
                            row["policy_mode"],
                            row["fallback_applied"],
                            row["rpm_throttled"],
                        )
                        for row in self.pg_buffer
                    ],
                )

            logger.info(f"Flushed {len(self.pg_buffer)} rows to PostgreSQL")
            self.pg_buffer.clear()

        except Exception as e:
            logger.error(f"Error flushing to PostgreSQL: {e}", exc_info=True)


async def main():
    """Main entry point"""
    worker = BatchWorker()

    # Handle shutdown signals
    loop = asyncio.get_event_loop()

    def signal_handler():
        logger.info("Received shutdown signal")
        worker.running = False

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, signal_handler)

    # Initialize and run
    try:
        await worker.initialize()
        await worker.run()
    except Exception as e:
        logger.error(f"Fatal error in batch worker: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
