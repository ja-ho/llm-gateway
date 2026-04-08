# LLM Gateway Workers

Kafka consumers for async data processing in the LLM Gateway system.

## Overview

The workers consume events from Kafka and route them to appropriate data stores:

- **kafka_postgres_worker.py**: Billing logs → PostgreSQL
- **kafka_clickhouse_worker.py**: Analytics events → ClickHouse

```
LiteLLM → Vector → Kafka → [WORKERS] → PostgreSQL / ClickHouse
```

## Architecture

### Data Flow

1. **LiteLLM Proxy** emits structured logs to stdout via `custom_callback.py`
2. **Vector** collects logs from Docker containers and routes to Kafka
3. **Kafka** acts as message queue (topic: `litellm-logs`)
4. **Workers** consume events and store in appropriate databases:
   - **PostgreSQL Billing Worker**: Processes `llm_usage` events for billing
   - **ClickHouse Analytics Worker**: Processes all analytics events

### Event Types

| Event Type | Description | Target Database |
|------------|-------------|-----------------|
| `llm_usage` | LLM API calls with token usage | PostgreSQL + ClickHouse |
| `session_event` | Session start/end events | ClickHouse |
| `api_request` | API request audit logs | ClickHouse |
| `tool_permission` | Tool usage permission decisions | ClickHouse |
| `tool_execution` | Tool execution results | ClickHouse |
| `code_modification` | Code changes tracking | ClickHouse |
| `git_activity` | Git commits/PRs tracking | ClickHouse |

## Workers

### 1. PostgreSQL Billing Worker

**Purpose**: Store billing-relevant data (token usage, costs) in PostgreSQL for transactional queries.

**Features**:
- Filters only `llm_usage` events
- Batch processing (default: 100 events)
- Connection pooling (5-20 connections)
- Manual offset commit for reliability
- Graceful shutdown on SIGTERM/SIGINT

**Target Table**: `token_usage_logs`

**Configuration**:
```bash
# Kafka
KAFKA_BROKERS=kafka:9092
KAFKA_TOPIC=litellm-logs
KAFKA_GROUP_ID=postgres-billing-worker

# PostgreSQL
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_DB=llm_gateway
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<secret>

# Worker Settings
BATCH_SIZE=100  # Events per poll
```

**Metrics**:
- `processed_count`: Total events processed
- `error_count`: Total errors encountered
- Logs every 100 events processed

### 2. ClickHouse Analytics Worker

**Purpose**: Store all analytics events in ClickHouse for OLAP queries and dashboards.

**Features**:
- Processes all 7 event types
- Event routing to appropriate tables
- Batch inserts using JSONEachRow format
- HTTP-based ClickHouse client
- Large batch size (default: 1000 events)

**Target Tables**:
- `llm_usage_logs` - LLM API usage
- `session_events` - Session tracking
- `audit_events` - API/tool audit logs
- `code_activity` - Code modification tracking

**Configuration**:
```bash
# Kafka
KAFKA_BROKERS=kafka:9092
KAFKA_TOPIC=litellm-logs
KAFKA_GROUP_ID=clickhouse-analytics-worker

# ClickHouse
CLICKHOUSE_URL=http://clickhouse:8123
CLICKHOUSE_DB=llm_gateway
CLICKHOUSE_USER=default
CLICKHOUSE_PASSWORD=<secret>

# Worker Settings
BATCH_SIZE=1000  # Higher for analytics
```

**Metrics**:
- `processed_count` (by event type): llm_usage, session_event, audit_events, code_activity
- `error_count`: Total errors
- Logs every 1000 events processed

## Deployment

### Docker Compose

Workers are deployed as separate containers in `docker-compose.yml`:

```yaml
services:
  postgres-billing-worker:
    build:
      context: ./workers
      dockerfile: Dockerfile
    command: ["python", "-u", "kafka_postgres_worker.py"]
    environment:
      - KAFKA_BROKERS=kafka:9092
      - POSTGRES_HOST=postgres
      # ... other env vars
    depends_on:
      - kafka
      - postgres

  clickhouse-analytics-worker:
    build:
      context: ./workers
      dockerfile: Dockerfile
    command: ["python", "-u", "kafka_clickhouse_worker.py"]
    environment:
      - KAFKA_BROKERS=kafka:9092
      - CLICKHOUSE_URL=http://clickhouse:8123
      # ... other env vars
    depends_on:
      - kafka
      - clickhouse
```

### Production Deployment

**Scaling**:
- Run multiple worker instances for horizontal scaling
- Each worker uses unique `KAFKA_GROUP_ID` for parallel consumption
- ClickHouse worker can handle 10K+ events/second per instance

**Monitoring**:
- Workers log metrics every 100-1000 events
- Use Kafka consumer lag monitoring
- Track `error_count` for health checks

**Reliability**:
- Workers use manual offset commit (only on success)
- Failed batches are retried automatically by Kafka
- Graceful shutdown prevents data loss

## Development

### Local Testing

1. Start dependencies:
```bash
docker-compose up -d kafka postgres clickhouse
```

2. Run worker locally:
```bash
cd workers
pip install -r requirements.txt

# PostgreSQL worker
export KAFKA_BROKERS=localhost:9093
export POSTGRES_HOST=localhost
export POSTGRES_PASSWORD=postgres
python kafka_postgres_worker.py

# ClickHouse worker
export CLICKHOUSE_URL=http://localhost:8123
python kafka_clickhouse_worker.py
```

3. Send test events to Kafka:
```bash
# Use kafka-console-producer or your test script
kafka-console-producer --broker-list localhost:9093 --topic litellm-logs
```

### Testing Event Processing

Sample event (llm_usage):
```json
{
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
    "team_id": "team_456",
    "team_name": "Engineering",
    "agent_id": "agent_789",
    "session_id": "sess_abc123"
  }
}
```

## Troubleshooting

### Worker Not Consuming Events

1. Check Kafka connectivity:
```bash
docker exec -it llm-gateway-kafka kafka-topics --list --bootstrap-server localhost:9092
```

2. Check consumer group:
```bash
kafka-consumer-groups --bootstrap-server localhost:9092 --group postgres-billing-worker --describe
```

3. Check worker logs:
```bash
docker logs llm-gateway-postgres-billing-worker
```

### Database Connection Errors

**PostgreSQL**:
```bash
# Test connection
docker exec -it llm-gateway-postgres psql -U postgres -d llm_gateway -c "SELECT 1"
```

**ClickHouse**:
```bash
# Test connection
curl http://localhost:8123/ping
```

### High Consumer Lag

- Increase `BATCH_SIZE` for higher throughput
- Scale workers horizontally (multiple instances)
- Check database write performance

### Event Transformation Errors

- Check event schema matches expected format
- Review worker logs for transformation exceptions
- Validate ClickHouse table schema matches worker transforms

## Performance

### Benchmarks

**PostgreSQL Billing Worker**:
- ~1000 events/second per instance
- Average latency: 5-10ms per event
- Batch size: 100 (tunable)

**ClickHouse Analytics Worker**:
- ~10,000 events/second per instance
- Average latency: 1-2ms per event (batch)
- Batch size: 1000 (tunable)

### Tuning

**For higher throughput**:
```bash
BATCH_SIZE=1000  # Larger batches
# Scale horizontally (multiple workers)
```

**For lower latency**:
```bash
BATCH_SIZE=10  # Smaller batches
# Single worker per consumer group
```

## Redis Configuration

The LLM Gateway uses Redis for rate limiting and caching. Redis can be deployed in two modes:

### Standalone Mode (Default)

For development and small deployments:

```bash
# Environment variables
REDIS_MODE=standalone
REDIS_URL=redis://localhost:6379/0
```

### Cluster Mode (Production)

For high availability and horizontal scaling (10K+ users):

```bash
# Environment variables
REDIS_MODE=cluster
REDIS_CLUSTER_NODES=redis-cluster:6379
# Or specify multiple nodes:
# REDIS_CLUSTER_NODES=redis-0:6379,redis-1:6379,redis-2:6379
```

**Features**:
- 3 master nodes + 3 replica nodes
- Automatic sharding across 16,384 hash slots
- 600 total connections (100 per node)
- Read from replicas for better performance
- Automatic failover

**Deployment**:

See detailed documentation in `docs/redis-cluster.md` for:
- Kubernetes deployment instructions
- Cluster initialization
- Monitoring and operations
- Troubleshooting guide
- Performance tuning

Quick start:
```bash
# Deploy Redis Cluster to Kubernetes
./k8s/deploy-redis-cluster.sh deploy

# Initialize cluster
./k8s/deploy-redis-cluster.sh init

# Verify status
./k8s/deploy-redis-cluster.sh status

# Test cluster
./k8s/deploy-redis-cluster.sh test
```

**Testing**:

```bash
# Unit tests (verify cluster logic without actual cluster)
pytest tests/unit/test_redis_cluster_unit.py -v

# Integration testing (in Kubernetes)
./k8s/deploy-redis-cluster.sh deploy
./k8s/deploy-redis-cluster.sh init
./k8s/deploy-redis-cluster.sh test
```

## Dependencies

See `requirements.txt`:
- `kafka-python==2.0.2` - Kafka client
- `asyncpg==0.29.0` - PostgreSQL async client
- `httpx==0.26.0` - HTTP client for ClickHouse
- `python-json-logger==2.0.7` - Structured logging

## CI/CD

### Continuous Integration

Workers are automatically tested on every push/PR:

```yaml
# .github/workflows/ci.yml
- Unit Tests: Test worker logic without dependencies
- Integration Tests: Test with Kafka, PostgreSQL, ClickHouse
- Build Validation: Validate Docker image builds
```

Run tests locally:
```bash
# Unit tests
pytest tests/unit/test_workers.py -v

# Integration tests (requires docker-compose services)
docker-compose up -d kafka postgres clickhouse
pytest tests/integration/test_workers_integration.py -v
```

### Continuous Deployment

Workers are automatically built and pushed to GitHub Container Registry:

```yaml
# .github/workflows/cd.yml
- name: Build and push workers image
  uses: docker/build-push-action@v5
  with:
    context: ./workers
    file: ./workers/Dockerfile
    push: true
    tags: ghcr.io/${{ github.repository }}-workers:${{ github.ref_name }}
```

**Image Tags**:
- `ghcr.io/org/repo-workers:main` - Latest production
- `ghcr.io/org/repo-workers:develop` - Staging
- `ghcr.io/org/repo-workers:v1.0.0` - Release tags

## Deployment

### Docker Compose Deployment

Deploy workers using Docker Compose:

```bash
# Start all workers
./scripts/deploy-workers.sh dev start

# Stop workers
./scripts/deploy-workers.sh dev stop

# Restart workers
./scripts/deploy-workers.sh dev restart

# Show worker logs
./scripts/deploy-workers.sh dev logs

# Check worker status
./scripts/deploy-workers.sh dev status

# Check worker health
./scripts/deploy-workers.sh dev health

# Scale workers (multiple replicas)
./scripts/deploy-workers.sh dev scale 3
```

**Environments**:
- `dev` - Development (uses .env.dev)
- `staging` - Staging (uses .env.staging)
- `prod` - Production (uses .env.prod)

### Kubernetes Deployment

Deploy workers to Kubernetes:

```bash
# Setup secrets (first time only)
cp k8s/workers-secrets.yaml.template k8s/workers-secrets.yaml
# Edit k8s/workers-secrets.yaml with actual secrets
kubectl apply -f k8s/workers-secrets.yaml

# Deploy workers
./k8s/deploy.sh dev apply

# Check status
./k8s/deploy.sh dev status

# Show logs
./k8s/deploy.sh dev logs postgres-billing-worker
./k8s/deploy.sh dev logs clickhouse-analytics-worker

# Scale workers
./k8s/deploy.sh dev scale postgres-billing-worker 5
./k8s/deploy.sh dev scale clickhouse-analytics-worker 10

# Delete workers
./k8s/deploy.sh dev delete
```

**Kubernetes Resources**:
- Deployments: 2 workers with configurable replicas
- HorizontalPodAutoscaler: Auto-scaling based on CPU/memory
- PodDisruptionBudget: High availability during updates
- ConfigMap: Worker configuration
- Secrets: Database credentials

**Auto-scaling**:
- PostgreSQL worker: 2-10 replicas (70% CPU, 80% memory)
- ClickHouse worker: 3-20 replicas (70% CPU, 80% memory)

## Monitoring & Alerting

### Key Metrics

1. **Consumer Lag**: Track using Kafka monitoring tools
2. **Error Rate**: Monitor `error_count` logs
3. **Throughput**: Events processed per second
4. **Database Write Latency**: Query execution time

### Recommended Alerts

- Consumer lag > 10,000 messages
- Error rate > 1% of processed events
- Worker restarts (crash loop detection)
- Database connection failures

## License

See repository root LICENSE file.
