"""
LLM Gateway Workers

Kafka consumers for async data processing:
- kafka_postgres_worker: Billing logs → PostgreSQL
- kafka_clickhouse_worker: Analytics events → ClickHouse
"""

__version__ = "1.0.0"
