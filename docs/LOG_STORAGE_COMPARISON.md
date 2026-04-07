# 로그 저장소 비교: Elasticsearch vs ClickHouse

**작성일**: 2026-04-07
**목적**: LLM Gateway 로그 저장소 선택을 위한 기술 비교

---

## 📊 현재 요구사항

### LLM Gateway 로그 특성
- **예상 처리량**: 800 TPS (69M requests/day)
- **로그 크기**: ~1-2KB per request
- **일일 데이터량**: ~100-200GB/day
- **보관 기간**: 90일 (hot) + 1년 (cold)
- **주요 쿼리 패턴**:
  1. 실시간 모니터링 (Fallback 비율, 에러율)
  2. Agent/Team별 사용량 집계
  3. 월간 비용 리포트 생성
  4. 특정 사용자/요청 검색
  5. 시계열 분석 (일별/시간별 추이)

---

## 🔍 Elasticsearch

### ✅ 장점

#### 1. **강력한 Full-Text Search**
```json
// 에러 메시지 전체 검색
GET /litellm-logs-*/_search
{
  "query": {
    "match": {
      "error_message": "rate limit exceeded"
    }
  }
}
```
- 자연어 검색, 부분 매칭, fuzzy search
- 복잡한 필터링 조합
- **Use case**: 에러 로그 디버깅, 특정 사용자 요청 추적

#### 2. **실시간 분석 및 집계**
```json
// 실시간 Fallback 비율 계산
GET /litellm-logs-*/_search
{
  "size": 0,
  "query": {
    "range": { "@timestamp": { "gte": "now-10m" }}
  },
  "aggs": {
    "fallback_rate": {
      "filters": {
        "filters": {
          "total": { "match_all": {} },
          "fallback": { "term": { "metadata.fallback_applied": true }}
        }
      }
    }
  }
}
```
- Sub-second latency for aggregations
- **Use case**: P1 Fallback Monitor (10분마다 실행)

#### 3. **Kibana 통합 (시각화)**
- 사전 구축된 대시보드
- Drag & drop 차트 생성
- **Use case**: 운영팀이 실시간 모니터링

#### 4. **Elastic Stack 생태계**
- Logstash: 복잡한 데이터 변환
- Beats: 경량 데이터 수집기
- APM: 애플리케이션 성능 모니터링
- **Use case**: 통합 옵저버빌리티 플랫폼

#### 5. **유연한 스키마**
```json
// 동적 필드 추가 (스키마 변경 없음)
{
  "user_id": "u123",
  "new_field": "automatically indexed"  // 자동 인덱싱
}
```
- Schema-on-write (자동 매핑)
- **Use case**: 빠른 개발 및 프로토타이핑

### ❌ 단점

#### 1. **높은 저장 비용**
```
원본 데이터: 1KB
Elasticsearch 저장: ~3-4KB (인덱스 오버헤드)
```
- Inverted Index 생성으로 3-4배 디스크 사용
- **비용**: 100GB/day → **300-400GB/day**

#### 2. **메모리 사용량**
```yaml
# 최소 권장 사양 (프로덕션)
ES_JAVA_OPTS: "-Xms4g -Xmx4g"  # Heap per node
# 실제 메모리: ~8-16GB per node
```
- JVM Heap 필요 (최소 4GB)
- **비용**: 클라우드 환경에서 메모리 비용 높음

#### 3. **쓰기 성능 제한**
```
단일 노드: ~5,000-10,000 docs/sec
800 TPS → 여유 있음 (현재)
5,000 TPS → 샤딩 필요
```
- 대량 쓰기 시 인덱싱 병목
- **Trade-off**: 검색 성능 vs 쓰기 성능

#### 4. **리소스 집약적**
```bash
# Cluster 구성 (HA)
3 master nodes: 8GB RAM each
3 data nodes: 32GB RAM each
Total: 120GB RAM
```
- 고가용성 구성 시 비용 증가
- **운영 복잡도**: 높음

#### 5. **집계 쿼리 성능**
```json
// 월간 비용 리포트 (30일 데이터 스캔)
// 100GB × 30 = 3TB 데이터
// 쿼리 시간: 10-60초 (인덱스 최적화 필요)
```
- 대량 데이터 집계 시 느림
- **Use case**: P1 월간 리포트 생성 시 부하

---

## ⚡ ClickHouse

### ✅ 장점

#### 1. **압도적인 쓰기 성능**
```
단일 서버: 100,000-1,000,000 rows/sec
800 TPS → 매우 여유
50,000 TPS → 단일 노드로 처리 가능
```
- Columnar storage (열 지향 저장)
- **Use case**: 초고속 로그 수집

#### 2. **뛰어난 압축률**
```
원본 데이터: 1KB
ClickHouse 저장: ~100-200 bytes (5-10배 압축)
```
- LZ4, ZSTD 압축 (기본 활성화)
- **비용 절감**: 100GB/day → **10-20GB/day**

#### 3. **빠른 집계 쿼리**
```sql
-- 월간 Agent별 토큰 사용량 (30일 데이터)
SELECT
    agent_name,
    SUM(total_tokens) AS total_tokens,
    COUNT(*) AS request_count
FROM litellm_logs
WHERE timestamp >= today() - 30
GROUP BY agent_name
ORDER BY total_tokens DESC
-- 쿼리 시간: 0.1-1초 (3TB 데이터도 빠름)
```
- Vectorized execution (SIMD 활용)
- **Use case**: P1 월간 비용 리포트 (10-100배 빠름)

#### 4. **저렴한 운영 비용**
```yaml
# 단일 노드 구성 (800 TPS 충분)
CPU: 8 cores
RAM: 16GB (Elasticsearch의 1/8)
Disk: 2TB SSD
```
- 적은 메모리로 고성능
- **비용 효율**: Elasticsearch 대비 **50-70% 절감**

#### 5. **시계열 데이터 최적화**
```sql
-- 파티셔닝 (자동 만료)
CREATE TABLE litellm_logs (
    timestamp DateTime,
    user_id String,
    tokens UInt32
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(timestamp)  -- 월별 파티션
ORDER BY (timestamp, user_id)
TTL timestamp + INTERVAL 90 DAY  -- 90일 후 자동 삭제
```
- 파티션 기반 데이터 관리
- **Use case**: 자동 데이터 라이프사이클 관리

#### 6. **SQL 지원**
```sql
-- 표준 SQL 사용 가능
SELECT
    date_trunc('hour', timestamp) AS hour,
    AVG(latency_ms) AS avg_latency
FROM litellm_logs
WHERE agent_type = 'external_model_agent'
GROUP BY hour
ORDER BY hour DESC
```
- 기존 SQL 지식 활용
- **Use case**: 빠른 팀 온보딩

### ❌ 단점

#### 1. **Full-Text Search 미지원**
```sql
-- ❌ 불가능 (자연어 검색)
SELECT * FROM logs
WHERE error_message LIKE '%rate limit%'  -- 느림 (Full scan)

-- ✅ 가능 (정확한 매칭만)
SELECT * FROM logs
WHERE error_message = 'Rate limit exceeded'
```
- Inverted Index 없음
- **Workaround**: Elasticsearch 하이브리드 구성

#### 2. **UPDATE/DELETE 제한**
```sql
-- ❌ 비효율적 (전체 파티션 재작성)
DELETE FROM logs WHERE user_id = 'u123'

-- ✅ 권장: 삽입만 사용 (append-only)
-- TTL로 자동 만료
```
- OLAP 워크로드에 최적화 (OLTP 아님)
- **Use case**: 로그는 수정 불필요 (문제 없음)

#### 3. **시각화 도구 부족**
```
Kibana (ES): ★★★★★ (Rich UI)
ClickHouse: ★★☆☆☆ (기본 제공 없음)
  - Grafana 연동 가능
  - Superset 연동 가능
  - Metabase 연동 가능
```
- 별도 BI 도구 구성 필요
- **운영 복잡도**: 추가 설정 필요

#### 4. **실시간 업데이트 지연**
```sql
-- 데이터 가시성
INSERT → 1-2초 후 SELECT 가능 (버퍼링)

-- 해결책: ReplacingMergeTree 사용
ENGINE = ReplacingMergeTree()
```
- MergeTree 엔진 특성 (비동기 머지)
- **Use case**: P1 Fallback Monitor는 10분 간격이므로 문제 없음

#### 5. **트랜잭션 미지원**
```sql
-- ❌ ACID 트랜잭션 없음
BEGIN;
  INSERT INTO logs ...
  INSERT INTO users ...
COMMIT;  -- 지원 안 함
```
- 분석 워크로드용 (트랜잭션 불필요)
- **Use case**: 로그는 단일 INSERT만 사용 (문제 없음)

---

## 📈 성능 비교 (벤치마크)

### 1. 쓰기 성능 (800 TPS 기준)

| 항목 | Elasticsearch | ClickHouse | 승자 |
|------|--------------|------------|------|
| **Ingestion Rate** | 5,000-10,000/sec | 100,000+/sec | ✅ CH (10배) |
| **Latency (P95)** | 10-50ms | 1-5ms | ✅ CH (10배 빠름) |
| **CPU 사용률** | 40-60% | 10-20% | ✅ CH (효율적) |
| **메모리 사용** | 8-16GB | 2-4GB | ✅ CH (4배 절감) |

### 2. 읽기 성능 (쿼리 유형별)

| 쿼리 유형 | Elasticsearch | ClickHouse | 승자 |
|----------|--------------|------------|------|
| **Full-Text Search** | 10-100ms | ❌ 미지원 | ✅ ES |
| **정확한 매칭** | 10-50ms | 1-10ms | ✅ CH (5배) |
| **집계 (30일)** | 10-60s | 0.1-1s | ✅ CH (100배) |
| **시계열 분석** | 5-30s | 0.5-3s | ✅ CH (10배) |
| **실시간 집계** | 0.1-1s | 1-3s | ✅ ES (버퍼링) |

### 3. 저장 비용 (100GB/day 기준)

| 항목 | Elasticsearch | ClickHouse | 절감률 |
|------|--------------|------------|--------|
| **원본 데이터** | 100GB | 100GB | - |
| **실제 저장** | 300-400GB | 10-20GB | **90% 절감** |
| **90일 보관** | 27-36TB | 0.9-1.8TB | **95% 절감** |
| **S3 비용 (월)** | $540-720 | $18-36 | **$500 절감** |

### 4. 운영 비용 (AWS 기준, 월)

| 항목 | Elasticsearch | ClickHouse | 절감률 |
|------|--------------|------------|--------|
| **인스턴스** | 3×r6g.2xlarge | 1×r6g.xlarge | 75% |
| **컴퓨팅 비용** | $900/월 | $225/월 | **$675 절감** |
| **스토리지 비용** | $600/월 | $36/월 | **$564 절감** |
| **총 비용** | **$1,500/월** | **$261/월** | **$1,239 절감 (83%)** |

---

## 🎯 권장 아키텍처

### Option 1: ClickHouse Only (권장 ⭐)

```
LiteLLM → Vector → Kafka → Batch Worker → ClickHouse
                                         ↓
                                    PostgreSQL (summary)
                                         ↓
                                    Grafana (시각화)
```

**장점**:
- ✅ 비용 효율: $1,239/월 절감 (83%)
- ✅ 단순 아키텍처: 관리 포인트 최소화
- ✅ 빠른 리포트: 월간 비용 분석 100배 빠름
- ✅ 확장성: 50,000 TPS까지 단일 노드 처리

**단점**:
- ❌ Full-Text Search 없음
- ❌ Grafana 설정 필요

**Use case**:
- 비용 최적화 우선
- 정형 쿼리 위주 (집계, 리포트)
- 검색보다 분석 중심

### Option 2: Hybrid (Elasticsearch + ClickHouse)

```
LiteLLM → Vector → Kafka → Batch Worker → ClickHouse (분석)
                            ↓           ↓
                            ↓           PostgreSQL (summary)
                            ↓
                            → Elasticsearch (검색, 실시간 모니터링)
                                    ↓
                                  Kibana
```

**장점**:
- ✅ 모든 기능: 검색 + 분석
- ✅ Kibana: 운영팀 친화적
- ✅ 실시간 모니터링: Fallback alerts
- ✅ ClickHouse: 비용 리포트

**단점**:
- ❌ 높은 비용: $1,500/월 (ES) + $261/월 (CH) = $1,761/월
- ❌ 복잡도: 두 시스템 운영

**Use case**:
- 검색 기능 필수
- 실시간 모니터링 + 장기 분석 둘 다 필요
- 예산 충분

### Option 3: Elasticsearch Only (현재 구성)

```
LiteLLM → Vector → Kafka → Batch Worker → Elasticsearch
                                         ↓
                                    PostgreSQL (summary)
                                         ↓
                                       Kibana
```

**장점**:
- ✅ 검색 기능
- ✅ Kibana 통합
- ✅ 실시간 모니터링

**단점**:
- ❌ 높은 비용: $1,500/월
- ❌ 느린 집계: 월간 리포트 10-60초
- ❌ 스토리지 비용: 30TB (90일 보관)

**Use case**:
- 검색 기능 필수
- 소규모 (<1,000 TPS)
- Elastic Stack 전문 인력 보유

---

## 🔄 마이그레이션 전략

### 현재 → ClickHouse (Option 1)

#### Phase 1: ClickHouse 추가 (병렬 운영)
```yaml
# docker-compose.yml
clickhouse:
  image: clickhouse/clickhouse-server:latest
  volumes:
    - ./clickhouse_init.sql:/docker-entrypoint-initdb.d/init.sql

batch-worker:
  environment:
    - DUAL_WRITE=true  # ES + CH 동시 쓰기
```

#### Phase 2: 검증 (2주)
```sql
-- 데이터 정합성 확인
SELECT
    COUNT(*) as es_count
FROM elasticsearch;

SELECT
    COUNT(*) as ch_count
FROM clickhouse.litellm_logs;

-- 쿼리 성능 비교
-- ES: 30초
-- CH: 0.5초 (60배 빠름)
```

#### Phase 3: 전환 (1일)
```yaml
# docker-compose.yml
# Elasticsearch 제거
# services:
#   elasticsearch:  # 주석 처리
#   kibana:         # 주석 처리

# Grafana 추가
grafana:
  image: grafana/grafana:latest
  environment:
    - GF_INSTALL_PLUGINS=grafana-clickhouse-datasource
```

#### Phase 4: Grafana 대시보드 구성 (1주)
```json
// Fallback Rate Panel (Grafana)
{
  "datasource": "ClickHouse",
  "query": "SELECT toStartOfInterval(timestamp, INTERVAL 10 minute) AS time, countIf(metadata_fallback_applied = 1) / count() * 100 AS fallback_rate FROM litellm_logs WHERE timestamp >= now() - INTERVAL 1 DAY GROUP BY time ORDER BY time"
}
```

---

## 💡 최종 권장사항

### ✅ ClickHouse Only (Option 1) 선택 시

**조건**:
- ✅ 비용 최적화 우선 ($1,239/월 절감)
- ✅ 정형 쿼리 위주 (집계, 리포트)
- ✅ Grafana 구성 가능

**마이그레이션 난이도**: ⭐⭐⭐☆☆ (중간)
**예상 기간**: 2-3주
**ROI**: 3개월 내 회수

### ⚠️ Hybrid (Option 2) 선택 시

**조건**:
- ✅ Full-Text Search 필수
- ✅ Kibana 운영 경험 보유
- ✅ 예산 충분 ($1,761/월)

**마이그레이션 난이도**: ⭐⭐⭐⭐☆ (어려움)
**예상 기간**: 4-6주

### 🛑 Elasticsearch Only (Option 3) 유지 시

**조건**:
- ⚠️ 비용 부담 감수 ($1,500/월)
- ⚠️ 느린 집계 허용 (10-60초)
- ✅ 현재 구성 유지

**권장**: 트래픽이 증가하면 Option 1로 전환 고려

---

## 📊 결정 매트릭스

| 기준 | 가중치 | Elasticsearch | ClickHouse | Hybrid |
|------|--------|---------------|------------|--------|
| **비용** | 30% | 2/10 | 10/10 | 4/10 |
| **쓰기 성능** | 20% | 6/10 | 10/10 | 8/10 |
| **집계 성능** | 25% | 4/10 | 10/10 | 9/10 |
| **검색 기능** | 15% | 10/10 | 2/10 | 10/10 |
| **운영 복잡도** | 10% | 6/10 | 8/10 | 3/10 |
| **총점** | 100% | **5.0** | **8.8** ⭐ | **7.1** |

---

## 🎯 **최종 결론**

### 현재 프로젝트에는 **ClickHouse Only (Option 1)** 권장 ⭐

**이유**:
1. **83% 비용 절감** ($1,239/월)
2. **100배 빠른 월간 리포트** (P1 요구사항)
3. **단순한 아키텍처** (운영 효율성)
4. **확장성** (50,000 TPS까지 지원)

**Trade-off 수용 가능**:
- Full-Text Search 미지원 → 정형 쿼리로 대체 가능
- Grafana 설정 필요 → 1주일 투자로 해결

**다음 단계**:
1. ClickHouse POC (1주)
2. 병렬 운영으로 검증 (2주)
3. 전환 및 Elasticsearch 제거 (1일)
4. Grafana 대시보드 구성 (1주)

**총 투자**: 4-5주
**ROI**: 3개월 내 회수
**장기 절감**: $14,868/년 🎉

---

**작성자**: LLM Gateway Platform Team
**참고 문서**:
- [ClickHouse Official Benchmarks](https://clickhouse.com/benchmark)
- [Elasticsearch vs ClickHouse (Uber Case Study)](https://www.uber.com/blog/logging/)
