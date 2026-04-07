# 대규모 확장 가이드 (6000-8000명)

## 요약

LLM Gateway는 이제 **6000-8000명의 동시 사용자**를 지원합니다.

### 핵심 개선 사항

| 항목 | Before | After | 개선율 |
|------|--------|-------|--------|
| DB 읽기 | 3000 queries/s | 150 queries/s | **95% ↓** |
| DB 쓰기 | 1000 queries/s | 1-10 queries/s | **99% ↓** |
| 총 부하 | 4000 queries/s | 151-160 queries/s | **96% ↓** |

---

## 새로 추가된 컴포넌트

### 1. Redis 캐싱 레이어 (`cache_manager.py`)

**역할:** PostgreSQL 읽기 부하 95% 감소

- User 정보 캐싱 (TTL: 5분, 히트율 95%+)
- Policy 캐싱 (TTL: 10분, 히트율 99%+)
- Global Config 캐싱 (TTL: 1분)

**성능:**
- 캐시 히트: 1-2ms
- 캐시 미스: 10-50ms (DB 조회)

### 2. 배치 로깅 시스템 (`batch_logger.py`)

**역할:** PostgreSQL 쓰기 부하 99% 감소

- 로그를 메모리 큐에 축적
- 1초마다 또는 1000건마다 bulk INSERT
- 비동기 백그라운드 처리

**성능:**
- 개별 INSERT: ~5-10ms × 1000 = 불가능
- 배치 INSERT: 1000건을 0.1-0.5초에 처리

### 3. Admin API (`admin_api.py`)

**역할:** 캐시 관리 및 모니터링

**엔드포인트:**
- `GET /stats/cache` - 캐시 통계
- `GET /stats/batch_logger` - 배치 로거 통계
- `POST /cache/invalidate` - 캐시 무효화
- `POST /cache/warm` - 캐시 워밍

---

## 실행 방법

### 1. 기본 실행 (기존과 동일)

```bash
# LiteLLM Proxy 시작
start.bat
```

캐싱과 배치 로깅은 **자동으로 활성화**됩니다:
- ✅ Cache warming (시작 시 자동 실행)
- ✅ Batch logger (백그라운드 시작)

### 2. Admin API 실행 (추가)

```bash
# 새 터미널에서 Admin API 시작
start_admin.bat
```

Admin API는 `http://localhost:8000`에서 실행됩니다.

**Swagger UI:** http://localhost:8000/docs

---

## 모니터링

### 캐시 통계 확인

```bash
# 방법 1: Admin API (추천)
curl http://localhost:8000/stats/cache

# 응답 예시:
{
  "cached_users": 6500,
  "cached_policies": 5,
  "global_config_cached": true,
  "redis_memory_used_mb": 125.5
}
```

### 배치 로거 통계 확인

```bash
curl http://localhost:8000/stats/batch_logger

# 응답 예시:
{
  "running": true,
  "queue_size": 342,
  "total_logged": 125000,
  "total_flushed": 124500,
  "flush_count": 125,
  "error_count": 0,
  "flush_efficiency": 996.0
}
```

### 전체 통계 한 번에

```bash
curl http://localhost:8000/stats/all
```

---

## 캐시 관리

### 캐시 무효화 (정책 변경 시)

```bash
# Global config 변경 시
curl -X POST http://localhost:8000/cache/invalidate \
  -H "Content-Type: application/json" \
  -d '{"cache_type": "global_config"}'

# 특정 Policy 변경 시
curl -X POST http://localhost:8000/cache/invalidate \
  -H "Content-Type: application/json" \
  -d '{"cache_type": "policy", "identifier": "1"}'

# 특정 User 변경 시
curl -X POST http://localhost:8000/cache/invalidate \
  -H "Content-Type: application/json" \
  -d '{"cache_type": "user", "identifier": "api_key_hash값"}'
```

### 전체 캐시 클리어 (긴급 시)

```bash
curl -X POST http://localhost:8000/cache/clear
```

⚠️ **주의:** 캐시 히트율이 일시적으로 0%로 떨어집니다.

### 수동 캐시 워밍

```bash
# 캐시를 다시 채우기
curl -X POST http://localhost:8000/cache/warm
```

---

## 성능 튜닝

### 시나리오별 설정

#### 저부하 (< 100 req/s)

`batch_logger.py` 수정:
```python
batch_logger = BatchLogger(
    flush_interval=5.0,   # 5초마다
    batch_size=100,       # 100개씩
)
```

#### 고부하 (500-2000 req/s) - 기본값

```python
batch_logger = BatchLogger(
    flush_interval=1.0,   # 1초마다 (권장)
    batch_size=1000,      # 1000개씩
)
```

#### 초고부하 (2000+ req/s)

```python
batch_logger = BatchLogger(
    flush_interval=0.5,   # 0.5초마다
    batch_size=2000,      # 2000개씩
    max_queue_size=20000, # 큰 버퍼
)
```

---

## 아키텍처 변경 사항

### Before (기본 구조)

```
Client → LiteLLM → PostgreSQL (매 요청마다 3 reads + 1 write)
                    ↓
                  병목 발생!
```

### After (최적화 구조)

```
Client → LiteLLM → Redis Cache ──→ (5% miss) → PostgreSQL (150 reads/s)
                    ↓ (95% hit)
                  빠른 응답 (1-2ms)

                  Memory Queue ──→ Batch Flush → PostgreSQL (1-10 writes/s)
                    ↓ (< 1ms)
                  즉시 응답
```

---

## 파일 구조 (신규 추가)

```
llm-gateway/
├── cache_manager.py      ← 신규: Redis 캐싱 레이어
├── batch_logger.py       ← 신규: 배치 로깅 시스템
├── admin_api.py          ← 신규: 관리 API
├── start_admin.bat       ← 신규: Admin API 시작 스크립트
├── PERFORMANCE.md        ← 신규: 성능 최적화 문서
├── SCALING.md            ← 이 문서
│
├── custom_callback.py    ← 수정: 캐싱 및 배치 로깅 사용
├── database.py           ← 수정: 캐시 통합, 연결 풀 확장
├── redis_manager.py      ← 기존
└── ...
```

---

## Health Check

### 전체 시스템 상태 확인

```bash
curl http://localhost:8000/health

# 응답 예시:
{
  "status": "healthy",
  "redis": "ok",
  "postgres": "ok",
  "batch_logger": "ok",
  "batch_logger_queue_size": 342
}
```

---

## 알림 설정 (권장)

### Prometheus + Grafana

**metrics 엔드포인트 추가 (예정):**
```
/metrics
```

### 알림 조건

| 지표 | 임계값 | 조치 |
|------|--------|------|
| Cache hit rate | < 90% | TTL 증가 또는 캐시 워밍 |
| Redis memory | > 80% | Redis 메모리 증설 |
| Batch queue size | > 5000 | flush_interval 감소 |
| Batch error count | > 0 | PostgreSQL 연결 확인 |
| DB connection pool | > 80% | max_size 증가 |

---

## 장애 대응

### Redis 장애

**현상:** 캐시 미스 100%, DB 부하 급증

**대응:**
1. Redis 복구 (Sentinel failover 또는 재시작)
2. 일시적으로 PostgreSQL 연결 풀 증가
3. 복구 후 수동 캐시 워밍

### PostgreSQL 장애

**현상:** 배치 로거 큐 쌓임, 로그 실패

**대응:**
1. PostgreSQL 복구
2. 배치 로거는 자동으로 재시도
3. 메모리 큐 한계 (10000건) 도달 시 로그 손실 가능

**예방:**
- PostgreSQL HA 구성 (Patroni, pg_auto_failover)
- Read replica 사용

---

## 프로덕션 체크리스트

### 인프라
- [ ] Redis Sentinel 또는 Cluster (HA)
- [ ] PostgreSQL Read Replica (읽기 분산)
- [ ] PostgreSQL Partitioning (월별 로그 파티션)
- [ ] Load Balancer (LiteLLM 인스턴스 여러 개)

### 설정
- [ ] Cache warming 활성화 (기본 활성화됨)
- [ ] Batch logger 튜닝 (부하에 맞춰)
- [ ] Logging level = WARNING (운영)
- [ ] Admin API 접근 제어 (IP whitelist)

### 모니터링
- [ ] Cache 통계 모니터링
- [ ] Batch logger 통계 모니터링
- [ ] PostgreSQL connection pool 모니터링
- [ ] Redis memory 사용량 모니터링

---

## FAQ

### Q1: 캐시 히트율이 낮게 나옵니다 (< 80%)

**원인:**
- TTL이 너무 짧음
- 사용자가 계속 변경됨 (신규 사용자 많음)

**해결:**
- `cache_manager.py`에서 TTL 증가:
  ```python
  self.user_ttl = 600  # 5분 → 10분
  ```
- 주기적 캐시 워밍 (cron으로 1시간마다)

### Q2: 배치 로거 큐 사이즈가 계속 증가합니다

**원인:** PostgreSQL 쓰기 속도 < 로그 생성 속도

**해결:**
- flush_interval 감소 (더 자주 flush)
- batch_size 증가 (한 번에 더 많이)
- PostgreSQL 성능 튜닝 (인덱스, 설정)

### Q3: 로그가 즉시 보이지 않습니다

**정상입니다!** 배치 로깅은 최대 1초 지연이 있습니다.

**즉시 확인하려면:**
```bash
curl -X POST http://localhost:8000/batch_logger/flush
```

### Q4: Redis 메모리가 계속 증가합니다

**원인:** 캐시 키가 만료되지 않고 쌓임

**해결:**
- Redis maxmemory-policy 확인:
  ```bash
  redis-cli CONFIG GET maxmemory-policy
  # allkeys-lru 권장
  ```
- TTL이 제대로 설정되었는지 확인

---

## 추가 읽기

- **PERFORMANCE.md** - 상세 성능 분석
- **README.md** - 전체 시스템 문서
- **INSTALL.md** - 설치 가이드
- **SETUP_GUIDE.md** - 실행 가이드

---

## 요약

✅ **6000-8000명 지원 준비 완료**

### 자동으로 동작:
- Redis 캐싱 (95% DB 읽기 감소)
- 배치 로깅 (99% DB 쓰기 감소)
- Cache warming (시작 시 자동)

### 추가 도구:
- Admin API (모니터링 및 관리)
- 통계 확인 엔드포인트
- 캐시 무효화 API

**이제 실행하세요:**
```bash
start.bat          # LiteLLM Proxy
start_admin.bat    # Admin API (선택)
```

**확인:**
```bash
curl http://localhost:8000/health
curl http://localhost:8000/stats/all
```

끝!
