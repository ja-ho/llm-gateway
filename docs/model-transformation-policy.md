# Model Transformation Policy - 설계 문서

## 개요

사용자/그룹의 **모델별 토큰 제한 초과 시** 자동으로 다른 모델로 전환하는 정책 시스템

## 핵심 기능

### 1. 모델별 토큰 제한
```json
{
  "claude-3-5-sonnet": 5000000,  // 5M 토큰 제한
  "gpt-4": 3000000,               // 3M 토큰 제한
  "claude-3-haiku": null          // 무제한
}
```
- **null 또는 0**: 무제한
- **정수값**: 해당 토큰 수만큼 제한

### 2. 명시적 변환 체인
```json
["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]
```
- **순서대로 시도**: 첫 번째 모델부터 제한 체크
- **마지막 모델 무제한 권장**: safety net

### 3. 기간 선택 (단일 선택)
- `daily`: 매일 자정(UTC) 초기화 → `20260414`
- `weekly`: 매주 월요일 00:00 초기화 (ISO week) → `2026W15`
- `monthly`: 매월 1일 00:00 초기화 → `202604`

### 4. 선택적 활성화
- `enable_model_transformation`: true/false
- 정책별로 개별 활성화 가능

## 정책적 결정사항

### 1. 토큰 기반 제한 (요청 수 X)
- **초기 제안**: 요청 수 기반 제한
- **최종 결정**: 토큰 기반 제한
- **이유**: 실제 비용과 직접 연관, 더 정확한 제어 가능

### 2. Redis Hash 구조 최적화
- **초기 제안**: `model_tokens:{user_id}:{model}:{date}` (개별 키)
- **최종 결정**: `model_tokens:{user_id}:{date}` → HASH `{model: tokens}`
- **이유**: 키 개수 1/3 감소 (90,000 → 30,000/월)

### 3. 단일 기간 선택
- **초기 제안**: 일별/주별/월별 동시 적용
- **최종 결정**: 하나만 선택
- **이유**: 복잡도 감소, 명확한 정책 관리

### 4. 월요일 기준 주
- **결정**: ISO week 기준 (Monday-based)
- **이유**: 업무 주간과 일치, 국제 표준

## 데이터베이스 구조

### usage_policies 테이블 추가 컬럼
```sql
model_token_limits JSONB DEFAULT '{}'::jsonb
transformation_chain JSONB DEFAULT '[]'::jsonb
model_limit_period VARCHAR(20) DEFAULT 'daily' CHECK (...)
enable_model_transformation BOOLEAN DEFAULT FALSE
```

## Redis 구조

### Hash 기반 사용량 추적
```
Key: model_tokens:{user_id}:{period_key}
Type: HASH
Fields:
  - claude-3-5-sonnet: 1500000
  - gpt-4: 500000
  - claude-3-haiku: 200000

TTL:
  - daily: 2 days
  - weekly: 8 days
  - monthly: 32 days
```

## 동작 흐름

### 요청 시 (async_pre_call_hook)
```
1. 인증
2. 정책 조회
3. 모델 권한 체크
4. **모델 변환 적용** ← NEW
   - enable_model_transformation 확인
   - 체인에서 사용 가능한 모델 찾기
   - 사용 가능한 모델로 교체
5. 전체 토큰 제한 체크
6. RPM throttling
```

### 응답 시 (async_log_success_event)
```
1. 일일 사용량 증가 (기존)
2. **모델별 사용량 증가** ← NEW
   - HINCRBY로 원자적 증가
   - 첫 증가시 TTL 설정
3. 로그 출력
```

## 예시 정책

### Engineering 팀 (일별 제한)
```json
{
  "policy_name": "engineering_with_model_limits",
  "daily_token_limit": 10000000,
  "model_token_limits": {
    "claude-3-5-sonnet": 5000000,
    "gpt-4": 3000000,
    "claude-3-haiku": null
  },
  "transformation_chain": ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"],
  "model_limit_period": "daily",
  "enable_model_transformation": true
}
```

### Data Science 팀 (주별 제한)
```json
{
  "policy_name": "data_science_weekly",
  "model_token_limits": {
    "claude-3-5-sonnet": 30000000,
    "claude-3-opus": 10000000,
    "llama-3-70b": null
  },
  "transformation_chain": ["claude-3-opus", "claude-3-5-sonnet", "llama-3-70b"],
  "model_limit_period": "weekly",
  "enable_model_transformation": true
}
```

## 변환 예시

### 시나리오: Sonnet 제한 초과
```
요청: claude-3-5-sonnet
현재 사용량:
  - claude-3-5-sonnet: 5,200,000 / 5,000,000 (초과!)
  - gpt-4: 2,000,000 / 3,000,000 (OK)
  - claude-3-haiku: 100,000 / unlimited

결과: gpt-4로 자동 전환

메타데이터:
  _model_transformed: true
  _original_model: "claude-3-5-sonnet"
  _transformed_model: "gpt-4"
```

### 시나리오: 모든 모델 초과
```
요청: claude-3-5-sonnet
현재 사용량:
  - claude-3-5-sonnet: 6,000,000 / 5,000,000 (초과)
  - gpt-4: 4,000,000 / 3,000,000 (초과)
  - claude-3-haiku: unlimited

결과: claude-3-haiku로 전환 (무제한 모델)
```

## 파일 변경 사항

### 1. migrations/004_model_transformation_policy.sql (NEW)
- usage_policies 컬럼 추가
- Helper 함수: get_model_usage_period_key()
- Validation 함수: validate_transformation_chain()
- 샘플 정책 3개

### 2. database.py
- get_user_policy() 쿼리 업데이트 (4개 컬럼 추가)
- get_period_key() 메서드 추가

### 3. custom_callback.py
- 5개 헬퍼 메서드 추가:
  - _get_period_key()
  - _get_model_usage()
  - _increment_model_usage()
  - _get_available_model_from_chain()
  - _apply_model_transformation()
- async_pre_call_hook() 통합 (line 274)
- async_log_success_event() 사용량 추적 (line 427)

### 4. tests/unit/test_model_transformation.py (NEW)
- 8개 테스트 클래스, 30+ 테스트 케이스

## 성능 영향

### Redis 키 최적화
- **이전**: 90,000 keys/month (1000 users × 3 models × 30 days)
- **현재**: 30,000 keys/month (1000 users × 30 days)
- **개선**: **67% 감소**

### 처리 시간
- **모델 변환 체크**: ~1-2ms (Redis HGET)
- **사용량 증가**: ~0.5ms (Redis HINCRBY)
- **총 추가 오버헤드**: **< 3ms**

## 호환성

### 하위 호환성
- `enable_model_transformation: false` (기본값)
- 기존 정책 동작 변경 없음
- 선택적 활성화 필요

### 마이그레이션
```bash
# Migration 실행
psql -U postgres -d llm_gateway -f migrations/004_model_transformation_policy.sql

# 정책 업데이트 (선택적)
UPDATE usage_policies SET
  enable_model_transformation = TRUE,
  model_token_limits = '{"claude-3-5-sonnet": 5000000}'::jsonb,
  transformation_chain = '["claude-3-5-sonnet", "claude-3-haiku"]'::jsonb
WHERE policy_name = 'your_policy';
```

## 모니터링

### 로그 확인
```bash
# 모델 변환 이벤트 확인
grep "_model_transformed.*true" /var/log/vector/litellm-usage.log

# 변환 통계
cat litellm-usage.log | jq 'select(.metadata._model_transformed == true) | {original: .metadata._original_model, transformed: .metadata._transformed_model}' | sort | uniq -c
```

### ClickHouse 쿼리
```sql
-- 모델 변환 통계
SELECT
  metadata._original_model as original,
  metadata._transformed_model as transformed,
  count(*) as transform_count
FROM llm_usage_logs
WHERE metadata._model_transformed = true
GROUP BY original, transformed
ORDER BY transform_count DESC;

-- 모델별 사용량 (일별)
SELECT
  model,
  sum(total_tokens) as tokens,
  count(*) as requests
FROM llm_usage_logs
WHERE date = today()
GROUP BY model;
```

## 제약사항

1. **체인 마지막 무제한 모델 권장**: 모든 모델 초과 시 fallback 필요
2. **Redis 의존성**: Redis 장애 시 fail-open (사용량 체크 스킵)
3. **실시간 동기화 없음**: 분산 환경에서 미세한 초과 가능 (acceptable)

## 향후 개선사항

1. **예측 기반 변환**: 사용 패턴 분석으로 사전 전환
2. **비용 최적화**: 비용 기반 변환 체인 자동 생성
3. **알림 기능**: 제한 80% 도달 시 알림
4. **대시보드**: 모델별 사용 현황 시각화
