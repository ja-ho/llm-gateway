# 정책 시스템 (Usage Policies)

LLM Gateway의 계층적 정책 시스템 문서

## 정책 우선순위

**Agent > Group > User > Global** (가장 구체적인 정책이 우선)

```
Agent Policy (최우선)
  ↓ (없으면)
Group Policy
  ↓ (없으면)
User Policy
  ↓ (없으면)
Global Policy (기본값)
```

## 정책 테이블 구조

### usage_policies

| 필드 | 타입 | 설명 |
|------|------|------|
| **id** | SERIAL | 정책 ID (PK) |
| **policy_name** | VARCHAR(50) | 정책 이름 (UNIQUE) |
| **description** | TEXT | 정책 설명 |

#### 1. 토큰 제한 (Token Limits)

| 필드 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| use_daily_limit | BOOLEAN | FALSE | 일일 제한 활성화 |
| use_monthly_limit | BOOLEAN | FALSE | 월간 제한 활성화 |
| daily_token_limit | BIGINT | NULL | 일일 토큰 제한 |
| monthly_token_limit | BIGINT | NULL | 월간 토큰 제한 |
| over_limit_action | VARCHAR(20) | 'BLOCK' | 제한 초과 시 동작 |
| fallback_model | VARCHAR(50) | 'claude-3-haiku-20240307' | Fallback 모델 |

**over_limit_action 옵션:**
- `BLOCK`: 요청 차단 (429 Too Many Requests)
- `FALLBACK`: 저렴한 모델로 전환 (fallback_model 사용)
- `RPM_THROTTLE`: RPM 제한 모드로 전환 (초과 후 분당 N회 허용)

#### 2. RPM 제한 (Requests Per Minute)

| 필드 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| rpm_limit | INT | 12 | 일일 한도 초과 후 분당 요청 수 |
| auto_apply_to_members | BOOLEAN | FALSE | 그룹 멤버에게 자동 적용 |

**동작 방식:**
1. 일일 토큰 한도 소진
2. `over_limit_action = 'RPM_THROTTLE'`인 경우
3. 분당 `rpm_limit`회 요청만 허용 (12 req/min = 5초당 1회)

#### 3. 모델별 제한 (Model-Specific Limits)

| 필드 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| model_token_limits | JSONB | `{}` | 모델별 토큰 제한 |
| transformation_chain | JSONB | `[]` | 모델 변환 체인 |
| model_limit_period | VARCHAR(20) | 'daily' | 제한 기간 (daily/weekly/monthly) |
| enable_model_transformation | BOOLEAN | FALSE | 모델 변환 활성화 |

**예시 (model_token_limits):**
```json
{
  "claude-opus-4": {"daily": 100000, "monthly": 2000000},
  "gpt-4o": {"daily": 50000}
}
```

**예시 (transformation_chain):**
```json
[
  {"from": "claude-opus-4", "to": "claude-sonnet-4", "threshold": 0.8},
  {"from": "claude-sonnet-4", "to": "claude-3-5-haiku-20241022", "threshold": 0.95}
]
```

#### 4. 비용 제한 (Cost Limits)

| 필드 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| use_daily_cost_limit | BOOLEAN | FALSE | 일일 비용 제한 활성화 |
| use_monthly_cost_limit | BOOLEAN | FALSE | 월간 비용 제한 활성화 |
| daily_cost_limit | DECIMAL(10,4) | NULL | 일일 비용 한도 ($) |
| monthly_cost_limit | DECIMAL(10,4) | NULL | 월간 비용 한도 ($) |
| cost_over_limit_action | VARCHAR(20) | 'INHERIT_TOKEN' | 비용 초과 시 동작 |
| budget_over_action | VARCHAR(30) | 'INHERIT_COST' | 예산 초과 시 동작 |

**cost_over_limit_action 옵션:**
- `BLOCK`: 요청 차단
- `FALLBACK_FREE`: 무료 모델로 전환 (llama-3-70b 등)
- `RPM_THROTTLE`: RPM 제한 모드
- `INHERIT_TOKEN`: 토큰 제한 정책 상속

**budget_over_action 옵션:**
- `BLOCK`: 즉시 차단
- `BLOCK_WITH_SUGGESTION`: 차단 + 저렴한 모델 추천
- `AUTO_TRANSFORM`: 자동으로 저렴한 모델로 변환
- `FALLBACK_FREE`: 무료 모델로 전환
- `RPM_THROTTLE`: RPM 제한
- `INHERIT_COST`: cost_over_limit_action 상속

#### 5. PEAK 정책 (Dynamic Peak Detection)

| 필드 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| enable_peak_detection | BOOLEAN | FALSE | PEAK 감지 활성화 |
| peak_time_start | VARCHAR(5) | '00:00' | PEAK 시간 시작 (HH:MM) |
| peak_time_end | VARCHAR(5) | '00:00' | PEAK 시간 종료 (HH:MM) |
| ttft_percentile | INT | 75 | TTFT 백분위수 (0-100) |
| ttft_enter_sec | FLOAT | 5.0 | PEAK 진입 임계값 (초) |
| ttft_exit_sec | FLOAT | 2.0 | PEAK 종료 임계값 (초) |
| daily_token_cap | BIGINT | NULL | PEAK 시 일일 캡 |
| peak_rpm_limit | INT | 25 | PEAK 시 RPM 제한 |
| min_ttft_samples | INT | 10 | 최소 샘플 수 |

**동작 방식:**
1. TTFT (Time To First Token) 모니터링
2. P75 TTFT > 5초 → PEAK 모드 진입
3. P75 TTFT < 2초 → PEAK 모드 종료 (Hysteresis)
4. PEAK 모드 시 `peak_rpm_limit` 적용

**제약조건:** `ttft_exit_sec < ttft_enter_sec` (Hysteresis 보장)

## 글로벌 설정

### global_config

| 필드 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| use_global_daily_limit | BOOLEAN | TRUE | 전역 일일 제한 |
| use_global_monthly_limit | BOOLEAN | TRUE | 전역 월간 제한 |
| global_daily_limit | BIGINT | - | 전역 일일 토큰 한도 |
| global_monthly_limit | BIGINT | - | 전역 월간 토큰 한도 |
| global_over_limit_action | VARCHAR(20) | 'BLOCK' | 전역 초과 동작 |
| global_fallback_model | VARCHAR(50) | 'claude-3-haiku-20240307' | 전역 Fallback 모델 |
| system_pause | BOOLEAN | FALSE | 시스템 일시 중지 |
| budget_warning_threshold_1 | INT | 80 | 예산 경고 임계값 1 (%) |
| budget_warning_threshold_2 | INT | 90 | 예산 경고 임계값 2 (%) |

## 정책 적용 예시

### 예시 1: 기본 토큰 제한 정책

```sql
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    over_limit_action
) VALUES (
    'basic-tier',
    TRUE,
    1000000,  -- 1M tokens/day
    'BLOCK'
);
```

### 예시 2: RPM Throttle 정책

```sql
INSERT INTO usage_policies (
    policy_name,
    use_daily_limit,
    daily_token_limit,
    over_limit_action,
    rpm_limit
) VALUES (
    'throttle-tier',
    TRUE,
    5000000,  -- 5M tokens/day
    'RPM_THROTTLE',
    12  -- 분당 12회
);
```

### 예시 3: 비용 기반 정책

```sql
INSERT INTO usage_policies (
    policy_name,
    use_daily_cost_limit,
    daily_cost_limit,
    cost_over_limit_action
) VALUES (
    'budget-tier',
    TRUE,
    50.00,  -- $50/day
    'BLOCK_WITH_SUGGESTION'
);
```

### 예시 4: PEAK 정책

```sql
INSERT INTO usage_policies (
    policy_name,
    enable_peak_detection,
    ttft_enter_sec,
    ttft_exit_sec,
    peak_rpm_limit
) VALUES (
    'dynamic-peak',
    TRUE,
    5.0,   -- P75 > 5초: PEAK 진입
    2.0,   -- P75 < 2초: PEAK 종료
    25     -- PEAK 시 25 req/min
);
```

## 정책 할당

### 그룹에 정책 할당

```sql
UPDATE groups
SET policy_id = (SELECT id FROM usage_policies WHERE policy_name = 'basic-tier')
WHERE group_name = 'Engineering';
```

### 사용자에 정책 할당

```sql
UPDATE users
SET policy_id = (SELECT id FROM usage_policies WHERE policy_name = 'vip-tier')
WHERE email = 'cto@company.com';
```

### Agent에 정책 할당

```sql
UPDATE agents
SET policy_id = (SELECT id FROM usage_policies WHERE policy_name = 'automation-tier')
WHERE agent_name = 'ci-cd-bot';
```

## Redis 캐시 키

정책은 Redis에 캐시되어 빠른 조회 제공:

```
policy:{user_id}           # 사용자 정책 (JSON)
bucket:{user_id}:{YYYYMMDD}  # 일일 토큰 사용량
rpm:{user_id}:{YYYYMMDDHHMM}  # RPM 카운터
ttft:{user_id}:{minute_key}   # TTFT sorted set (PEAK 감지)
```

## 정책 조회 (Cold Start)

```python
# custom_callback.py - _get_user_policy()
policy = await db_manager.get_user_policy(user_id)

# 우선순위: Agent > Group > User > Default
daily_limit = COALESCE(
    agent_policy.daily_token_limit,
    group_policy.daily_token_limit,
    user_policy.daily_token_limit,
    0  # Unlimited
)
```

## 참고

- **Migration 003**: RPM Throttle 추가
- **Migration 004**: Model Transformation 추가
- **Migration 005**: Cost Limits + PEAK 정책 추가
- **Migration 006**: Budget-based rate limiting 추가

---

**작성일**: 2026-04-16
**관련 문서**:
- [로그 구조](./로그_LOGS.md)
- [README](../README.md)
