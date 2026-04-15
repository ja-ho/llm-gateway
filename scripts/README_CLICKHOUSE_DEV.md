# ClickHouse Development Scripts

개발 환경에서 ClickHouse를 관리하기 위한 유틸리티 스크립트 모음입니다.

## 📋 스크립트 목록

### 1. reset_clickhouse_dev (초기화)

**목적**: ClickHouse 개발 데이터베이스를 완전히 초기화합니다.

**경고**: 모든 데이터가 삭제됩니다!

**사용법**:
```bash
# Linux/Mac
./scripts/reset_clickhouse_dev.sh

# Windows
scripts\reset_clickhouse_dev.bat
```

**동작**:
1. ClickHouse 컨테이너 중지
2. 컨테이너 삭제
3. Volume 삭제 (`llm-gateway_clickhouse_dev_data`)
4. 깨끗한 상태로 리셋

**사용 시나리오**:
- 스키마 변경 후 완전히 새로 시작할 때
- `team_id` → `group_id` 마이그레이션 후
- 개발 환경 초기화

---

### 2. verify_clickhouse_schema (스키마 검증)

**목적**: ClickHouse 테이블이 올바른 스키마로 생성되었는지 확인합니다.

**사용법**:
```bash
# Linux/Mac
./scripts/verify_clickhouse_schema.sh

# Windows
scripts\verify_clickhouse_schema.bat
```

**검증 항목**:
- ✅ 데이터베이스 존재 확인
- ✅ 테이블 목록 확인
- ✅ `group_id`, `group_name` 컬럼 존재 확인
- ⚠️ `team_id` 컬럼이 있으면 경고 (마이그레이션 필요)
- ✅ Materialized Views 확인
- ✅ 인덱스 확인
- 📊 테이블별 row count, 크기 표시

**출력 예시**:
```
✅ ClickHouse container is running

📊 Checking database...
   ✓ Database: llm_gateway

📋 Checking tables...
   ✓ Table: llm_usage_logs
   ✓ Table: session_events
   ✓ Table: audit_events
   ✓ Table: code_activity

🔍 Verifying llm_usage_logs schema...
   ✓ Column 'group_id' found
   ✓ Column 'group_name' found

📊 Table row counts:
┌─table──────────────┬─rows─┬─size────┐
│ llm_usage_logs     │ 3.00 │ 1.23 KB │
│ session_events     │ 2.00 │ 892 B   │
└────────────────────┴──────┴─────────┘
```

---

### 3. insert_clickhouse_test_data (테스트 데이터 삽입)

**목적**: 개발/테스트용 샘플 데이터를 삽입합니다.

**사용법**:
```bash
# Linux/Mac
./scripts/insert_clickhouse_test_data.sh

# Windows
scripts\insert_clickhouse_test_data.bat
```

**삽입 데이터**:
- **llm_usage_logs**: 3개 레코드
  - Claude Sonnet 사용
  - GPT-4o → GPT-4o-mini 폴백
  - Claude Haiku 사용
- **session_events**: 2개 레코드 (session_start, session_end)
- **audit_events**: 2개 레코드 (tool_permission, api_request)
- **code_activity**: 2개 레코드 (file_edit, commit)

**쿼리 예시** (데이터 확인):
```bash
# 전체 데이터 조회
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT * FROM llm_gateway.llm_usage_logs FORMAT Pretty"

# Group별 토큰 합계
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT date, group_id, sum(total_tokens) as total
   FROM llm_gateway.llm_usage_logs
   GROUP BY date, group_id
   FORMAT Pretty"

# 시간대별 요청 수
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT hour, count() as requests
   FROM llm_gateway.llm_usage_logs
   GROUP BY hour
   ORDER BY hour
   FORMAT Pretty"
```

---

## 🚀 일반적인 워크플로우

### 시나리오 1: 처음 시작

```bash
# 1. ClickHouse 시작
docker-compose -f docker-compose.dev.yml up -d clickhouse

# 2. 10초 대기 (초기화 시간)
sleep 10

# 3. 스키마 확인
./scripts/verify_clickhouse_schema.sh

# 4. 테스트 데이터 삽입
./scripts/insert_clickhouse_test_data.sh

# 5. Worker 시작
docker-compose -f docker-compose.dev.yml up -d clickhouse-analytics-worker
```

---

### 시나리오 2: 스키마 변경 후 재시작

```bash
# 1. 기존 데이터 삭제 및 초기화
./scripts/reset_clickhouse_dev.sh

# 2. ClickHouse 재시작 (schema.sql 자동 실행됨)
docker-compose -f docker-compose.dev.yml up -d clickhouse

# 3. 10초 대기
sleep 10

# 4. 스키마 확인
./scripts/verify_clickhouse_schema.sh

# 5. 테스트 데이터 삽입
./scripts/insert_clickhouse_test_data.sh
```

---

### 시나리오 3: 마이그레이션 검증 (team_id → group_id)

```bash
# 1. 스키마 검증 (group_id 있는지 확인)
./scripts/verify_clickhouse_schema.sh

# 만약 team_id가 발견되면:
#   ⚠️  OLD Column 'team_id' found (migration needed!)

# 2. 초기화 필요
./scripts/reset_clickhouse_dev.sh

# 3. 재시작
docker-compose -f docker-compose.dev.yml up -d clickhouse
sleep 10

# 4. 다시 검증
./scripts/verify_clickhouse_schema.sh
#   ✓ Column 'group_id' found
#   ✓ Column 'group_name' found
```

---

## 🔧 트러블슈팅

### 문제: "ClickHouse container is not running"

```bash
# ClickHouse 시작
docker-compose -f docker-compose.dev.yml up -d clickhouse

# 로그 확인
docker logs llm-gateway-dev-clickhouse
```

### 문제: "Database 'llm_gateway' not found"

```bash
# schema.sql이 실행되지 않음 → Volume 삭제 후 재시작
./scripts/reset_clickhouse_dev.sh
docker-compose -f docker-compose.dev.yml up -d clickhouse
```

### 문제: Materialized Views가 안 보임

```bash
# Materialized Views는 백그라운드에서 생성됨
# 1-2분 대기 후 다시 확인
sleep 60
./scripts/verify_clickhouse_schema.sh
```

### 문제: 테스트 데이터가 안 보임

```bash
# 수동으로 확인
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT count() FROM llm_gateway.llm_usage_logs"

# 0이면 다시 삽입
./scripts/insert_clickhouse_test_data.sh
```

---

## 📊 유용한 ClickHouse 쿼리

### 전체 데이터 확인
```bash
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT * FROM llm_gateway.llm_usage_logs FORMAT Pretty LIMIT 10"
```

### Group별 일별 사용량
```bash
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT
     date,
     group_id,
     group_name,
     count() as requests,
     sum(total_tokens) as tokens,
     round(sum(estimated_cost), 4) as cost
   FROM llm_gateway.llm_usage_logs
   GROUP BY date, group_id, group_name
   ORDER BY date DESC, cost DESC
   FORMAT Pretty"
```

### 모델별 사용 통계
```bash
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT
     model,
     count() as requests,
     avg(latency_ms) as avg_latency,
     sum(total_tokens) as total_tokens
   FROM llm_gateway.llm_usage_logs
   GROUP BY model
   ORDER BY requests DESC
   FORMAT Pretty"
```

### Fallback 발생 통계
```bash
docker exec llm-gateway-dev-clickhouse clickhouse-client --query \
  "SELECT
     date,
     countIf(fallback_applied = 1) as fallback_count,
     count() as total_requests,
     round(fallback_count / total_requests * 100, 2) as fallback_rate
   FROM llm_gateway.llm_usage_logs
   GROUP BY date
   ORDER BY date DESC
   FORMAT Pretty"
```

---

## 📝 관련 파일

- **스키마 정의**: `clickhouse/schema.sql`
- **Worker 코드**: `workers/kafka_clickhouse_worker.py`
- **Docker Compose**: `docker-compose.dev.yml`

---

## ⚙️ 환경 변수

ClickHouse 관련 환경 변수 (`.env.dev`):

```bash
CLICKHOUSE_URL=http://clickhouse:8123
CLICKHOUSE_DB=llm_gateway
CLICKHOUSE_USER=default
CLICKHOUSE_PASSWORD=
```

---

## 🎯 다음 단계

1. ✅ 스키마 확인: `./scripts/verify_clickhouse_schema.sh`
2. ✅ 테스트 데이터 삽입: `./scripts/insert_clickhouse_test_data.sh`
3. 🔄 Worker 시작: `docker-compose -f docker-compose.dev.yml up -d clickhouse-analytics-worker`
4. 📊 Grafana 대시보드에서 확인 (포트 3000)

---

**문제가 있으면**: `docker logs llm-gateway-dev-clickhouse` 확인
