# 로그 시스템 (Token Usage Logs)

LLM Gateway의 사용량 로그 구조 및 타입 문서

## 로그 흐름

```
LiteLLM Proxy
  ↓ (stdout JSON)
Vector
  ↓ (aggregation)
Kafka (litellm-logs topic)
  ↓
kafka_postgres_worker
  ↓
PostgreSQL (token_usage_logs)
```

## token_usage_logs 테이블

### 스키마 (Migration 008 + 009)

| 필드 | 타입 | NULL | 설명 |
|------|------|------|------|
| **id** | BIGSERIAL | NOT NULL | 로그 ID (PK) |
| **user_id** | BIGINT | NULL | 사용자 ID (FK → users.id) |
| **group_id** | BIGINT | NULL | 그룹 ID (FK → groups.id) |
| **agent_id** | BIGINT | NULL | Agent ID (FK → agents.id) |
| **model** | VARCHAR(100) | NULL | 실행된 모델명 |
| **original_model** | VARCHAR(100) | NULL | 원래 요청 모델명 (Fallback 시) |
| **prompt_tokens** | INT | NOT NULL | 입력 토큰 수 (기본값: 0) |
| **completion_tokens** | INT | NOT NULL | 출력 토큰 수 (기본값: 0) |
| **total_tokens** | INT | NOT NULL | 총 토큰 수 (기본값: 0) |
| **latency_ms** | INTEGER | NULL | 요청 지연시간 (밀리초) |
| **group_name** | VARCHAR(100) | NULL | 그룹명 (비정규화, 빠른 쿼리용) |
| **agent_name** | VARCHAR(100) | NULL | Agent명 (비정규화) |
| **session_id** | VARCHAR(100) | NULL | 세션 ID (세션별 분석용) |
| **policy_mode** | VARCHAR(50) | NULL | 정책 모드 (BLOCK/FALLBACK/RPM_THROTTLE) |
| **is_redirected** | BOOLEAN | NOT NULL | Fallback 여부 (기본값: FALSE) |
| **created_at** | TIMESTAMP WITH TIME ZONE | NOT NULL | 생성 시각 (기본값: NOW) |

### 인덱스

```sql
-- 기본 인덱스
idx_logs_user_id         ON (user_id)
idx_logs_group_id        ON (group_id)
idx_logs_agent_id        ON (agent_id)
idx_logs_created_at      ON (created_at DESC)

-- 복합 인덱스
idx_logs_user_created    ON (user_id, created_at DESC)
idx_logs_group_created   ON (group_id, created_at DESC)
idx_logs_agent_created   ON (agent_id, created_at DESC)
idx_logs_group_time_model ON (group_id, created_at DESC, model)

-- 분석용 인덱스 (Migration 008)
idx_logs_session_id      ON (session_id) WHERE session_id IS NOT NULL
idx_logs_policy_mode     ON (policy_mode) WHERE policy_mode IS NOT NULL
idx_logs_model           ON (model)
idx_logs_redirected      ON (is_redirected, original_model) WHERE is_redirected = TRUE
```

## Kafka 이벤트 구조

### llm_usage 이벤트 (kafka_postgres_worker가 처리)

```json
{
  "event_type": "llm_usage",
  "timestamp": "2026-04-16T10:30:45.123Z",
  "user_id": 123,
  "model": "claude-3-5-sonnet-20241022",
  "tokens": {
    "prompt": 500,
    "completion": 1000,
    "total": 1500
  },
  "latency_ms": 2340,
  "metadata": {
    "group_id": 5,
    "group_name": "Engineering",
    "agent_id": 2,
    "agent_name": "code-assistant",
    "session_id": "sess_abc123",
    "policy_mode": "FALLBACK",
    "fallback_applied": true,
    "original_model": "claude-opus-4"
  }
}
```

### 타입 정의

```typescript
interface LLMUsageEvent {
  event_type: "llm_usage";
  timestamp: string;  // ISO 8601 format
  user_id: number;    // BIGINT
  model: string;

  tokens: {
    prompt: number;
    completion: number;
    total: number;
  };

  latency_ms: number;

  metadata: {
    group_id?: number;         // BIGINT, nullable
    group_name?: string;
    agent_id?: number;         // BIGINT, nullable
    agent_name?: string;
    session_id?: string;
    policy_mode?: "BLOCK" | "FALLBACK" | "RPM_THROTTLE";
    fallback_applied: boolean;
    original_model?: string;   // Fallback 시에만
  };
}
```

## 로그 삽입 (Worker)

```python
# kafka_postgres_worker.py
INSERT INTO token_usage_logs (
    user_id, group_id, agent_id, model,
    prompt_tokens, completion_tokens, total_tokens,
    latency_ms, created_at,
    group_name, agent_name, session_id,
    policy_mode, is_redirected, original_model
) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
```

## 주요 쿼리 패턴

### 1. 사용자별 일일 사용량

```sql
SELECT
    DATE(created_at) as date,
    SUM(total_tokens) as tokens,
    COUNT(*) as requests
FROM token_usage_logs
WHERE user_id = 123
  AND created_at >= CURRENT_DATE - INTERVAL '7 days'
GROUP BY DATE(created_at)
ORDER BY date DESC;
```

### 2. 그룹별 모델 사용 통계

```sql
SELECT
    group_name,
    model,
    COUNT(*) as requests,
    SUM(total_tokens) as total_tokens,
    AVG(latency_ms) as avg_latency_ms
FROM token_usage_logs
WHERE created_at >= CURRENT_DATE - INTERVAL '30 days'
  AND group_id IS NOT NULL
GROUP BY group_name, model
ORDER BY total_tokens DESC;
```

### 3. Fallback 통계

```sql
SELECT
    DATE(created_at) as date,
    COUNT(*) FILTER (WHERE policy_mode = 'FALLBACK') as fallback_count,
    COUNT(*) as total_requests,
    ROUND(100.0 * COUNT(*) FILTER (WHERE policy_mode = 'FALLBACK') / COUNT(*), 2) as fallback_pct
FROM token_usage_logs
WHERE created_at >= CURRENT_DATE - INTERVAL '7 days'
GROUP BY DATE(created_at)
ORDER BY date DESC;
```

### 4. 세션별 사용량

```sql
SELECT
    session_id,
    COUNT(*) as requests,
    SUM(total_tokens) as tokens,
    MIN(created_at) as session_start,
    MAX(created_at) as session_end,
    EXTRACT(EPOCH FROM (MAX(created_at) - MIN(created_at))) as duration_sec
FROM token_usage_logs
WHERE session_id IS NOT NULL
  AND created_at >= CURRENT_DATE
GROUP BY session_id
ORDER BY tokens DESC
LIMIT 10;
```

### 5. 성능 분석 (Latency)

```sql
SELECT
    model,
    COUNT(*) as requests,
    AVG(latency_ms) as avg_latency,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY latency_ms) as p50_latency,
    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms) as p95_latency,
    PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY latency_ms) as p99_latency
FROM token_usage_logs
WHERE created_at >= CURRENT_DATE
  AND latency_ms IS NOT NULL
GROUP BY model
ORDER BY requests DESC;
```

## 비용 계산

### 모델별 가격 ($/M tokens)

```python
PRICING = {
    # Anthropic
    "claude-opus-4": {"input": 15.0, "output": 75.0},
    "claude-sonnet-4": {"input": 3.0, "output": 15.0},
    "claude-3-5-sonnet-20241022": {"input": 3.0, "output": 15.0},
    "claude-3-5-haiku-20241022": {"input": 1.0, "output": 5.0},

    # OpenAI
    "gpt-4o": {"input": 5.0, "output": 15.0},
    "gpt-4o-mini": {"input": 0.15, "output": 0.6},

    # DeepSeek
    "deepseek-chat": {"input": 0.14, "output": 0.28},

    # Internal (무료)
    "llama-3-70b": {"input": 0.0, "output": 0.0},
}
```

### 비용 쿼리

```sql
-- Python에서 계산 후 집계
SELECT
    model,
    SUM(prompt_tokens) as prompt_tokens,
    SUM(completion_tokens) as completion_tokens,
    SUM(total_tokens) as total_tokens,
    COUNT(*) as requests
FROM token_usage_logs
WHERE user_id = 123
  AND created_at >= CURRENT_DATE - INTERVAL '30 days'
GROUP BY model;
```

```python
# Python에서 비용 계산
for row in rows:
    pricing = PRICING.get(row['model'], {"input": 0, "output": 0})
    input_cost = (row['prompt_tokens'] / 1_000_000) * pricing['input']
    output_cost = (row['completion_tokens'] / 1_000_000) * pricing['output']
    total_cost = input_cost + output_cost
```

## 로그 보관 정책

### 권장 보관 기간

- **Hot Storage (PostgreSQL)**: 90일
- **Warm Storage (S3 Parquet)**: 1년
- **Cold Storage (S3 Glacier)**: 7년

### 파티셔닝 (권장)

```sql
-- 월별 파티션
CREATE TABLE token_usage_logs_2026_04 PARTITION OF token_usage_logs
FOR VALUES FROM ('2026-04-01') TO ('2026-05-01');

CREATE TABLE token_usage_logs_2026_05 PARTITION OF token_usage_logs
FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');
```

## 비정규화 필드 (Denormalization)

**이유**: 빠른 분석 쿼리 (JOIN 없이 집계 가능)

```sql
-- group_name, agent_name은 비정규화
-- JOIN 없이 직접 GROUP BY 가능
SELECT group_name, SUM(total_tokens)
FROM token_usage_logs
WHERE created_at >= CURRENT_DATE
GROUP BY group_name;

-- vs 정규화된 경우 (느림)
SELECT g.group_name, SUM(l.total_tokens)
FROM token_usage_logs l
JOIN groups g ON l.group_id = g.id
WHERE l.created_at >= CURRENT_DATE
GROUP BY g.group_name;
```

## Worker 설정

```bash
# docker-compose.yml
KAFKA_BROKERS=kafka:9092
KAFKA_TOPIC=litellm-logs
KAFKA_GROUP_ID=postgres-billing-worker
BATCH_SIZE=100  # 배치 처리 크기
POSTGRES_HOST=postgres
POSTGRES_DB=llm_gateway
```

## 모니터링

### Worker 메트릭

```python
logger.info(f"Processed: {processed_count}, Errors: {error_count}")
logger.info(f"Batch size: {len(batch)}, Processing time: {elapsed_ms}ms")
```

### 로그 집계 상태

```sql
-- 최근 1시간 로그 수
SELECT COUNT(*) FROM token_usage_logs
WHERE created_at >= NOW() - INTERVAL '1 hour';

-- 지연된 로그 확인 (created_at vs NOW)
SELECT
    EXTRACT(EPOCH FROM (NOW() - MAX(created_at))) as lag_seconds
FROM token_usage_logs;
```

## 참고

- **Migration 003**: team_id → group_id
- **Migration 008**: Analytics 컬럼 추가 (latency_ms, session_id, policy_mode 등)
- **Migration 009**: UUID → BIGINT (성능 최적화)

---

**작성일**: 2026-04-16
**관련 문서**:
- [정책 시스템](./정책_POLICIES.md)
- [README](../README.md)
- [Workers](../workers/README.md)
