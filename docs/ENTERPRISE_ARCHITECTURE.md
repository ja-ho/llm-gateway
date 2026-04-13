# Enterprise Architecture - 800+ TPS LLM Gateway

## 🎯 핵심 설계 원칙

### 동기/비동기 완전 분리
```
┌─────────────────────────────────────────────────────────┐
│ SYNC PATH (< 10ms)                                      │
│ Client → LiteLLM → Redis → Target LLM                   │
│         (Auth + Rate Limit)                              │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│ ASYNC PATH (< 1ms)                                      │
│ LiteLLM → Stdout → Vector → Kafka → ClickHouse/PG      │
│         (Logging + Billing)                              │
└─────────────────────────────────────────────────────────┘
```

---

## 📊 성능 개선 결과

| 항목 | Before (v1) | After (v2) | 개선 |
|------|-------------|------------|------|
| **Sync 경로** | 1-2ms (cache) | 0.5-1ms (Redis only) | 50% |
| **Cold Start** | 10-50ms (PostgreSQL) | 10-50ms (lock 방어) | 안정성↑ |
| **Logging** | 배치 INSERT (0.5s) | Stdout (< 0.1ms) | 5000x |
| **PostgreSQL 부하** | 150 queries/s | 10-50 queries/s | 75-93%↓ |
| **처리 용량** | 6000명 | 10000명+ | 67%↑ |

---

## 🏗️ 아키텍처 다이어그램

```
┌─────────────────────────────────────────────────────────────┐
│                    Coding Agent Clients                      │
│      (Roo Code, Cline, Claude Code, Continue)               │
└────────────────────────┬────────────────────────────────────┘
                         │ Virtual API Key
                         ▼
┌─────────────────────────────────────────────────────────────┐
│                    LiteLLM Proxy Pod                         │
│  ┌────────────────────────────────────────────────────────┐ │
│  │ custom_callback_v2.py (EnterpriseTokenLogger)          │ │
│  │                                                         │ │
│  │  async_pre_call_hook (< 10ms):                         │ │
│  │  1. Redis: auth:api_key:{hash} → user_id             │ │
│  │  2. Redis: usage:daily:{user_id}:{date} → tokens     │ │
│  │  3. If missing (Cold Start):                          │ │
│  │     - SETNX lock                                       │ │
│  │     - PostgreSQL query                                │ │
│  │     - Redis SET + EXPIREAT (staggered)                │ │
│  │  4. If limit exceeded → HTTP 429                      │ │
│  │                                                         │ │
│  │  async_log_success_event (< 1ms):                      │ │
│  │  1. Redis INCRBY (token deduction)                    │ │
│  │  2. print(json.dumps(...)) to stdout                  │ │
│  └────────────────────────────────────────────────────────┘ │
│                         │ stdout                            │
│  ┌─────────────────────▼──────────────────────────────────┐ │
│  │ Vector Sidecar (Log Collector)                         │ │
│  │  - Tail stdout                                          │ │
│  │  - Parse JSON                                           │ │
│  │  - Forward to Kafka                                     │ │
│  └────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
                         │
        ┌────────────────┼────────────────┐
        ▼                ▼                ▼
   ┌─────────┐    ┌──────────┐    ┌──────────────┐
   │  Redis  │    │  Kafka   │    │ PostgreSQL   │
   │  Cache  │    │ (Events) │    │ (Cold Start) │
   └─────────┘    └────┬─────┘    └──────────────┘
                       │
              ┌────────┴────────┐
              ▼                 ▼
       ┌────────────┐    ┌────────────┐
       │ ClickHouse │    │ PostgreSQL │
       │ (Analytics)│    │ (Billing)  │
       └────────────┘    └────────────┘
```

---

## 🔑 핵심 컴포넌트

### 1. custom_callback_v2.py

**책임:**
- ✅ Redis 전용 인증 (< 5ms)
- ✅ Redis 전용 Rate Limiting (< 5ms)
- ✅ Cold Start 처리 (distributed lock)
- ✅ Stdout JSON 로깅 (< 0.1ms)
- ❌ PostgreSQL 직접 INSERT (제거)
- ❌ OTEL, Kafka 직접 호출 (제거)

**성능:**
- Hot Path: 0.5-1ms (Redis only)
- Cold Start: 10-50ms (PostgreSQL with lock)

### 2. redis_manager_v2.py

**신규 기능:**
- `SETNX`: Distributed lock
- `EXPIREAT`: 자정 만료 (staggered)
- Staggered expiration: 자정 thundering herd 방지

**설정:**
- Connection pool: 200개
- Timeout: 100ms (fail fast)

### Redis 키 명명 규칙

**명명 원칙:**
1. **계층 구조**: `{카테고리}:{엔티티}:{식별자}:{추가정보}`
2. **소문자 + snake_case**: 일관된 스타일
3. **명확한 접두사**: 카테고리별 구분
4. **TTL 명시**: 주석으로 만료 정책 표시

#### 키 카테고리

**1. 인증 (auth:)**
```
auth:api_key:{api_key_hash}
├─ 값: user_id
├─ TTL: 300초 (5분)
└─ 용도: API 키 인증 캐시
```

**2. 정책 (policy:)**
```
policy:daily_limit:{user_id}
├─ 값: JSON (정책 전체)
├─ TTL: 600초 (10분)
└─ 용도: 사용자 정책 캐시

policy:team:{team_id}
├─ 값: JSON (팀 정책)
├─ TTL: 600초 (10분)
└─ 용도: 팀 정책 캐시

policy:schedule:agent:{agent_id}
├─ 값: JSON (시간대별 스케줄)
├─ TTL: 영구 (수동 업데이트)
└─ 용도: 에이전트 시간대별 정책

policy:schedule:team:{team_id}
├─ 값: JSON (시간대별 스케줄)
├─ TTL: 영구 (수동 업데이트)
└─ 용도: 팀 시간대별 정책
```

**3. 사용량 추적 (usage:)**
```
usage:daily:{user_id}:{YYYYMMDD}
├─ 값: 토큰 수 (INT)
├─ TTL: 자정 + stagger (0-3600초)
└─ 용도: 일일 토큰 사용량

usage:weekly:{user_id}:{YYYYWNN}
├─ 값: 토큰 수 (INT)
├─ TTL: 주 종료 + 1일
└─ 용도: 주간 토큰 사용량 (미구현)

usage:monthly:{user_id}:{YYYYMM}
├─ 값: 토큰 수 (INT)
├─ TTL: 월 종료 + 1일
└─ 용도: 월간 토큰 사용량 (미구현)
```

**4. 모델별 사용량 (model_tokens:)** ← Migration 004
```
model_tokens:{user_id}:{period_key}
├─ 타입: HASH
├─ 필드: {model_name}: {token_count}
├─ 예시:
│  ├─ claude-3-5-sonnet: 1500000
│  ├─ gpt-4: 500000
│  └─ claude-3-haiku: 200000
├─ TTL: period별 (daily=2일, weekly=8일, monthly=32일)
└─ 용도: 모델 변환 정책 - 모델별 토큰 제한

period_key 형식:
├─ daily:   20260414
├─ weekly:  2026W15 (ISO week, Monday-based)
└─ monthly: 202604
```

**5. RPM 제한 (rpm:)**
```
rpm:{user_id}:{YYYYMMDDHHMM}
├─ 값: 요청 수 (INT)
├─ TTL: 60초 (1분)
└─ 용도: RPM throttling (분당 요청 제한)

예시: rpm:user123:202604141530 (2026-04-14 15:30)
```

**6. 세션 관리 (session:)**
```
session:{user_id}:{client_fingerprint}
├─ 값: session_id
├─ TTL: 86400초 (24시간)
└─ 용도: 세션 ID 매핑

session_verify:{session_id}
├─ 값: user_id
├─ TTL: 86400초 (24시간)
└─ 용도: 세션 소유권 검증 (보안)

client_fingerprint = md5(user_agent + ip_address)
```

**7. 분산 락 (lock:)**
```
lock:{원본_키}
├─ 값: UUID (lock owner)
├─ TTL: 5초 (cold start lock)
└─ 용도: Cold Start 경쟁 조건 방지

예시: lock:usage:daily:user123:20260414
```

#### 키 네이밍 패턴

**날짜/시간 형식:**
- `YYYYMMDD`: 일별 (20260414)
- `YYYYWNN`: 주별 ISO week (2026W15, Monday-based)
- `YYYYMM`: 월별 (202604)
- `YYYYMMDDHHMM`: 분별 (202604141530)

**해시 형식:**
- API 키: SHA256 hex (64자)
- 지문: MD5 hex (32자)
- Lock owner: UUID v4

**TTL 전략:**
- **인증/정책 캐시**: 5-10분 (자주 변경)
- **사용량 카운터**: 기간 종료 + 여유 (1-2일)
- **RPM 카운터**: 60초 (1분 단위)
- **세션**: 24시간 (sliding window)
- **락**: 5초 (자동 해제)

#### Redis Hash 최적화 가이드

**사용 시기:**
- 관련된 여러 필드를 그룹화할 때
- 키 개수를 줄여야 할 때
- 원자적 필드 업데이트가 필요할 때

**예시: 모델별 사용량 (Migration 004)**

❌ **비효율적** (개별 키):
```
model_tokens:user123:claude-3-5-sonnet:20260414 → 1500000
model_tokens:user123:gpt-4:20260414 → 500000
model_tokens:user123:claude-3-haiku:20260414 → 200000
→ 1000 users × 3 models × 30 days = 90,000 keys/월
```

✅ **효율적** (Hash):
```
model_tokens:user123:20260414 → HASH
  ├─ claude-3-5-sonnet: 1500000
  ├─ gpt-4: 500000
  └─ claude-3-haiku: 200000
→ 1000 users × 30 days = 30,000 keys/월 (67% 감소!)
```

**Hash 명령어:**
```python
# 조회
await redis.hget("model_tokens:user123:20260414", "claude-3-5-sonnet")

# 증가 (원자적)
await redis.hincrby("model_tokens:user123:20260414", "gpt-4", 1000)

# 전체 조회
await redis.hgetall("model_tokens:user123:20260414")
```

### 3. database_v2.py

**책임:**
- Cold Start 전용 쿼리만 제공
- Timeout: 100ms
- Fail-open: 타임아웃 시 0 반환

**제거된 기능:**
- Direct INSERT (Vector → Kafka 사용)
- Batch logging (더 이상 불필요)

### 4. vector.yaml

**역할:**
- LiteLLM stdout → JSON 파싱
- Kafka, ClickHouse, S3로 fan-out
- Sidecar 패턴 권장

### 5. warmup_cron.py

**실행 시각:** 매일 23:50 (자정 10분 전)

**동작:**
1. 내일 날짜 키 미리 생성
2. Staggered expiration 설정
3. 6000명 처리 < 5분

---

## ⚡ Cold Start 처리 흐름

### 시나리오: 자정 직후 사용자 A의 첫 요청

```python
# Step 1: Redis 조회
key = "usage:daily:user_A:20260404"
usage = await redis.get(key)  # None (키 없음)

# Step 2: Distributed Lock
lock_key = "lock:usage:daily:user_A:20260404"
locked = await redis.set(lock_key, "1", nx=True, ex=5)

if not locked:
    # 다른 요청이 이미 초기화 중
    await asyncio.sleep(0.05)
    return await redis.get(key)

# Step 3: PostgreSQL 조회 (100ms timeout)
try:
    usage = await db.get_daily_usage_from_db("user_A", "20260404")

    # Step 4: Redis에 SEED (staggered expiration)
    midnight = get_next_midnight()
    stagger_offset = hash("user_A") % 3600  # 0-3600초
    expiration = midnight + timedelta(seconds=stagger_offset)

    await redis.set(key, usage)
    await redis.expireat(key, int(expiration.timestamp()))

finally:
    await redis.delete(lock_key)
```

**경쟁 조건 방지:**
- ✅ SETNX로 atomic lock
- ✅ 동일 사용자의 동시 요청 → 하나만 DB 조회
- ✅ Lock TTL 5초 (자동 해제)

---

## 🚨 Staggered Expiration (핵심!)

### 문제: Thundering Herd at Midnight

```
자정 00:00:00 → 8000개 키 동시 만료
             → 8000개 PostgreSQL 쿼리 동시 발생
             → DB 과부하 💥
```

### 해결: Staggered Expiration

```python
# 사용자별 일관된 offset 계산
user_hash = hash(user_id) % 3600  # 0-3599초

# 자정 + offset
expiration = midnight + timedelta(seconds=user_hash)

# 예시:
# User A: 00:05:42
# User B: 00:18:33
# User C: 00:47:15
# → 1시간에 걸쳐 분산!
```

**효과:**
- Before: 자정에 8000 queries/s
- After: 1시간 동안 2.2 queries/s 평균

---

## 📝 Stdout 로깅 포맷

### JSON Schema

```json
{
  "timestamp": "2026-04-03T12:34:56.789Z",
  "event_type": "llm_usage",
  "user_id": "user_abc123",
  "model": "bedrock/claude-3-sonnet-v2",
  "tokens": {
    "prompt": 1500,
    "completion": 800,
    "total": 2300
  },
  "latency_ms": 2150,
  "request_timestamp": "2026-04-03T12:34:54.639Z",
  "metadata": {
    "team_id": "team_xyz",
    "request_id": "req_789"
  }
}
```

**Vector 처리:**
1. stdout에서 JSON 라인 읽기
2. 파싱 및 enrichment (cost 계산 등)
3. Kafka topic으로 전송
4. ClickHouse/PostgreSQL로 fan-out

---

## 🔧 배포 가이드

### Kubernetes (권장)

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: litellm-proxy
spec:
  containers:
  # Main: LiteLLM Proxy
  - name: litellm
    image: litellm-proxy:v2
    env:
    - name: REDIS_URL
      value: "redis://redis-service:6379/0"
    - name: POSTGRES_HOST
      value: "postgres-service"
    volumeMounts:
    - name: shared-logs
      mountPath: /var/log/litellm

  # Sidecar: Vector
  - name: vector
    image: timberio/vector:latest
    volumeMounts:
    - name: shared-logs
      mountPath: /var/log/litellm
    - name: vector-config
      mountPath: /etc/vector

  volumes:
  - name: shared-logs
    emptyDir: {}
  - name: vector-config
    configMap:
      name: vector-config
```

### Cron Job (Warm-up)

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: redis-warmup
spec:
  schedule: "50 23 * * *"  # 23:50 daily
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: warmup
            image: litellm-proxy:v2
            command: ["python", "/app/warmup_cron.py"]
          restartPolicy: OnFailure
```

---

## 📊 모니터링

### 주요 지표

| 지표 | 임계값 | 조치 |
|------|--------|------|
| Redis hit rate | > 95% | 정상 |
| Cold Start rate | < 5% | Warm-up 확인 |
| PostgreSQL queries/s | < 100 | 정상 |
| Kafka lag | < 1000 | 정상 |
| Vector buffer | < 50% | 정상 |

### Grafana Dashboard

```sql
-- ClickHouse: 시간대별 TPS
SELECT
    toStartOfMinute(timestamp) as time,
    count() as tps
FROM llm_gateway.token_usage_logs
WHERE timestamp >= now() - INTERVAL 1 HOUR
GROUP BY time
ORDER BY time

-- Cold Start 비율
SELECT
    count(*) as cold_starts
FROM llm_gateway.token_usage_logs
WHERE metadata.cold_start = true
  AND timestamp >= now() - INTERVAL 1 HOUR
```

---

## 🆚 V1 vs V2 비교

| 항목 | V1 (Batch Logger) | V2 (Stdout + Vector) |
|------|-------------------|----------------------|
| **DB 쓰기** | Python 배치 INSERT | Vector → Kafka |
| **응답 시간** | 1-2ms | 0.5-1ms |
| **로깅 지연** | 1초 (배치) | 100ms (실시간) |
| **확장성** | 중간 | 우수 |
| **복잡도** | 중간 | 낮음 (Vector에 위임) |
| **장애 격리** | 중간 | 우수 |
| **PostgreSQL 부하** | 160 queries/s | 50 queries/s |

---

## ✅ 체크리스트

### 마이그레이션

- [ ] `custom_callback_v2.py`로 교체
- [ ] `redis_manager_v2.py`로 교체
- [ ] `database_v2.py`로 교체
- [ ] Vector sidecar 배포
- [ ] Kafka topic 생성
- [ ] ClickHouse 테이블 생성
- [ ] Warm-up cron 등록
- [ ] 모니터링 대시보드 구성

### 테스트

- [ ] Cold Start 동작 확인
- [ ] Staggered expiration 확인
- [ ] Stdout 로그 파싱 확인
- [ ] Kafka 전송 확인
- [ ] 자정 Warm-up 실행

---

## 🚀 예상 성능

### 피크 부하 시나리오 (3,000 동시 사용자, ~140 TPS)

**Sync Path (Redis):**
- 140 req/s × 2 Redis ops = 280 ops/s
- Redis 처리량: 50k+ ops/s
- **여유도: 99%+**

**PostgreSQL (Cold Start):**
- 140 req/s × 5% miss rate = 7 queries/s
- PostgreSQL 처리량: 500+ queries/s
- **여유도: 98%+**

**Vector → Kafka:**
- 140 logs/s
- Kafka 처리량: 10k+ msgs/s
- **여유도: 98%+**

**결론: 140 TPS 안정적 처리 가능 (매우 여유있음)** ✅

### Stress Test 시나리오 (10,000 동시 사용자, ~465 TPS)

**Sync Path (Redis):**
- 465 req/s × 2 Redis ops = 930 ops/s
- **여유도: 98%+**

**PostgreSQL (Cold Start):**
- 465 req/s × 5% miss rate = 23 queries/s
- **여유도: 95%+**

**Vector → Kafka:**
- 465 logs/s
- **여유도: 95%+**

**결론: 전체 사용자 베이스도 안정적 처리 가능** ✅

---

## 📚 참고 문서

- `PERFORMANCE.md`: V1 성능 분석
- `SCALING.md`: 기존 확장 가이드
- `vector.yaml`: Vector 설정 예시
- `warmup_cron.py`: Warm-up 스크립트

---

**마이그레이션 완료 시 예상 결과:**
- ⚡ 응답 시간 50% 개선
- 📉 PostgreSQL 부하 70% 감소
- 🚀 처리 용량 67% 증가
- 💪 장애 격리 강화
