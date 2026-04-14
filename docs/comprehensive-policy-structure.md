# 전체 정책 구조 통합 정리

> 작성일: 2026-04-14
>
> 모델 변환 (Migration 004) + PEAK 정책 (Migration 005) 통합 설계

## 목차

1. [정책 개요](#정책-개요)
2. [3계층 정책 구조](#3계층-정책-구조)
3. [정책 우선순위](#정책-우선순위)
4. [데이터베이스 구조](#데이터베이스-구조)
5. [Redis 구조](#redis-구조)
6. [요청 처리 흐름](#요청-처리-흐름)
7. [정책 예시](#정책-예시)

---

## 정책 개요

### 전체 정책 맵

```
┌─────────────────────────────────────────────────────────────┐
│ 1. 기본 제한 정책 (Base Limit Policy)                        │
│    - 일일/월간 토큰 제한                                      │
│    - RPM 제한 (정적)                                         │
│    - 초과 시 동작: BLOCK / FALLBACK / RPM_THROTTLE           │
├─────────────────────────────────────────────────────────────┤
│ 2. 모델 변환 정책 (Model Transformation - Migration 004)     │
│    - 모델별 토큰 제한                                         │
│    - 변환 체인 (fallback 순서)                               │
│    - 일/주/월 단위 제한                                       │
├─────────────────────────────────────────────────────────────┤
│ 3. PEAK 동적 제어 정책 (PEAK Detection - Migration 005)      │
│    - TTFT 기반 동적 상태 전환                                 │
│    - 모델별 PEAK 적용 여부                                    │
│    - 시간대별 제어                                            │
└─────────────────────────────────────────────────────────────┘
```

---

## 3계층 정책 구조

### Level 1: 모델별 설정 (전역)

**목적**: 모델의 특성에 따른 전역 설정

```json
{
  "model_configs": {
    "claude-3-5-sonnet": {
      "enable_peak_detection": true,      // PEAK 적용 여부
      "enable_ttft_measurement": true,    // TTFT 측정 여부
      "model_type": "premium"             // 모델 분류
    },
    "claude-3-haiku": {
      "enable_peak_detection": false,     // 빠른 모델 → PEAK 불필요
      "enable_ttft_measurement": false,
      "model_type": "economy"
    },
    "gpt-4": {
      "enable_peak_detection": true,
      "enable_ttft_measurement": true,
      "model_type": "premium"
    },
    "llama-3-70b": {
      "enable_peak_detection": false,     // 로컬 모델 → PEAK 불필요
      "enable_ttft_measurement": false,
      "model_type": "local"
    }
  }
}
```

**저장 위치**: Redis `model_configs` (전역 설정)

**특징**:
- ✅ 모델별 PEAK 적용 여부 결정
- ✅ 모델별 TTFT 측정 여부 결정
- ✅ 전체 시스템에서 공통 사용
- ❌ 임계값/제한값은 여기서 설정 안 함

---

### Level 2: 그룹/사용자별 정책 (usage_policies)

**목적**: 조직/사용자별 제한 및 임계값 설정

```sql
-- usage_policies 테이블
CREATE TABLE usage_policies (
  id SERIAL PRIMARY KEY,
  policy_name VARCHAR(100) UNIQUE,

  -- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  -- 1. 기본 제한 정책
  -- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  use_daily_limit BOOLEAN DEFAULT FALSE,
  daily_token_limit BIGINT DEFAULT 0,
  use_monthly_limit BOOLEAN DEFAULT FALSE,
  monthly_token_limit BIGINT DEFAULT 0,
  over_limit_action VARCHAR(20),  -- BLOCK/FALLBACK/RPM_THROTTLE
  fallback_model VARCHAR(100),
  rpm_limit INT DEFAULT 12,       -- 정적 RPM 제한

  -- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  -- 2. 모델 변환 정책 (Migration 004)
  -- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  enable_model_transformation BOOLEAN DEFAULT FALSE,

  -- 모델별 토큰 제한
  model_token_limits JSONB DEFAULT '{}'::jsonb,
  -- {"claude-3-5-sonnet": 5000000, "gpt-4": 3000000, "haiku": null}

  -- 변환 체인
  transformation_chain JSONB DEFAULT '[]'::jsonb,
  -- ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]

  -- 제한 기간
  model_limit_period VARCHAR(20) DEFAULT 'daily',
  -- daily / weekly / monthly

  -- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  -- 3. PEAK 동적 제어 정책 (Migration 005)
  -- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  enable_peak_detection BOOLEAN DEFAULT FALSE,

  -- 시간대 제어
  peak_time_start VARCHAR(5) DEFAULT '00:00',  -- KST
  peak_time_end VARCHAR(5) DEFAULT '00:00',

  -- TTFT 임계값 (그룹/사용자별)
  ttft_percentile INT DEFAULT 75,
  ttft_enter_sec FLOAT DEFAULT 5.0,
  ttft_exit_sec FLOAT DEFAULT 2.0,

  -- PEAK 제한값 (그룹/사용자별)
  daily_token_cap BIGINT,           -- PEAK 진입 토큰 임계값
  peak_rpm_limit INT DEFAULT 25,    -- PEAK 시 RPM 제한
  min_ttft_samples INT DEFAULT 10,  -- 최소 샘플 수

  -- 제약 조건
  CHECK (ttft_exit_sec < ttft_enter_sec),
  CHECK (ttft_percentile >= 0 AND ttft_percentile <= 100),

  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW()
);
```

**특징**:
- ✅ 그룹/사용자별 TTFT 임계값 설정
- ✅ 그룹/사용자별 RPM 제한 설정
- ✅ 시간대 설정 (팀마다 다를 수 있음)
- ❌ 모델별 PEAK 적용 여부는 Level 1에서 결정

---

### Level 3: 정책 적용 우선순위

**계층 구조**:
```
Agent Policy (최우선)
  ├─ 기본 제한
  ├─ 모델 변환
  └─ PEAK 제어
       ↓
Group Policy (계층적 상속)
  ├─ 기본 제한
  ├─ 모델 변환
  └─ PEAK 제어
       ↓
User Policy
  ├─ 기본 제한
  ├─ 모델 변환
  └─ PEAK 제어
       ↓
Default (환경변수)
```

---

## 정책 우선순위

### 1. 모델별 PEAK 적용 여부 (Level 1 우선)

```python
# 요청 처리 시
model = data.get("model", "")

# Level 1: 모델별 설정 확인 (전역)
model_config = await get_model_config(model)
if not model_config.get("enable_peak_detection", False):
    # 이 모델은 PEAK 적용 안 함 → 종료
    return

# Level 2: 그룹/사용자별 정책 확인
policy = await get_user_policy(user_id)
if not policy.get("enable_peak_detection", False):
    # 이 사용자는 PEAK 비활성 → 종료
    return

# 둘 다 활성화된 경우에만 PEAK 체크
peak_state = await redis.get(f"peak_state:{user_id}")
if peak_state == "PEAK":
    # PEAK RPM 제한 적용 (Level 2 값 사용)
    if rpm_count > policy["peak_rpm_limit"]:
        raise HTTPException(429)
```

### 2. TTFT 측정 여부 (Level 1 우선)

```python
# 응답 후
model = kwargs.get("model", "")

# Level 1: 모델별 TTFT 측정 여부
model_config = await get_model_config(model)
if not model_config.get("enable_ttft_measurement", False):
    # 이 모델은 TTFT 측정 안 함 → 종료
    return

# Level 2: 그룹/사용자별 정책 활성화 확인
policy = await get_user_policy(user_id)
if not policy.get("enable_peak_detection", False):
    # PEAK 비활성이면 TTFT 불필요 → 종료
    return

# 둘 다 활성화된 경우에만 TTFT 측정
if is_streaming:
    ttft = response.created - start_time
    await record_ttft(ttft)
```

### 3. 모델 변환 (Migration 004) - 독립 동작

```python
# 모델 변환은 PEAK와 별개로 동작
if policy.get("enable_model_transformation", False):
    # 모델별 토큰 제한 확인
    model_usage = await get_model_usage(user_id, model, period_key)
    model_limit = policy["model_token_limits"].get(model)

    if model_limit and model_usage >= model_limit:
        # 변환 체인에서 다음 모델 찾기
        next_model = find_available_model(
            policy["transformation_chain"],
            policy["model_token_limits"]
        )
        if next_model:
            data["model"] = next_model
```

---

## 데이터베이스 구조

### ERD 요약

```
model_configs (Redis - 전역)
  ↓
usage_policies (PostgreSQL - 그룹/사용자별)
  ├─ 기본 제한 (daily_token_limit, rpm_limit, ...)
  ├─ 모델 변환 (model_token_limits, transformation_chain, ...)
  └─ PEAK 제어 (ttft_enter_sec, peak_rpm_limit, ...)
  ↓
groups (계층적)
  ├─ policy_id → usage_policies
  └─ allowed_models (모델 권한)
  ↓
users
  ├─ group_id → groups
  └─ user_policy_id → usage_policies (개인 예외)
```

---

## Redis 구조

### 전역 설정

```
model_configs → JSON
{
  "claude-3-5-sonnet": {
    "enable_peak_detection": true,
    "enable_ttft_measurement": true,
    "model_type": "premium"
  },
  ...
}
```

### 사용자별 데이터

```
# 기본 제한
usage:daily:{uid}:{YYYYMMDD}              → INT (토큰)
rpm:{uid}:{YYYYMMDDHHMM}                  → INT (요청 수)

# 모델 변환 (Migration 004)
model_tokens:{uid}:{period_key}           → HASH
  - claude-3-5-sonnet: 1500000
  - gpt-4: 500000

# PEAK 제어 (Migration 005)
ttft:global:{minute}                      → SORTED SET (TTFT 측정)
peak_state:{uid}                          → "PEAK" or None
peak_reason:{uid}                         → JSON
peak_users                                → SET
last_eval:{uid}                           → "1" (평가 가드)
low_sample_streak:{uid}                   → INT

# 정책 캐시
policy:daily_limit:{uid}                  → JSON (10분)
rate_limit:config                         → JSON (PEAK 전역)
rate_limit:config:pending                 → JSON (예약)
```

---

## 요청 처리 흐름

### 통합 흐름도

```
┌────────────────────────────────────────────────────────┐
│ 1. async_pre_call_hook (< 5ms)                        │
├────────────────────────────────────────────────────────┤
│ a. 인증 (JWT/API Key)                                  │
│ b. 정책 조회                                           │
│    - usage_policy (Level 2)                            │
│    - model_config (Level 1)                            │
│                                                        │
│ c. 모델 권한 체크                                      │
│    - allowed_models (그룹)                             │
│                                                        │
│ d. 모델 변환 (Migration 004)                           │
│    if enable_model_transformation:                     │
│      - model_tokens 확인                               │
│      - transformation_chain 적용                       │
│                                                        │
│ e. PEAK 상태 체크 (Migration 005)                      │
│    model_config = get_model_config(model)             │
│    if model_config["enable_peak_detection"] AND       │
│       policy["enable_peak_detection"]:                │
│      peak_state = redis.get(f"peak_state:{uid}")     │
│      if peak_state == "PEAK":                         │
│        rpm_check(policy["peak_rpm_limit"])           │
│                                                        │
│ f. 일일 토큰 제한 체크 (기본 제한)                      │
│    if usage >= daily_token_limit:                     │
│      if over_limit_action == "BLOCK": 429            │
│      elif over_limit_action == "RPM_THROTTLE":       │
│        rpm_check(policy["rpm_limit"])                │
└────────────────────────────────────────────────────────┘
                    │ 통과
                    ▼
┌────────────────────────────────────────────────────────┐
│ LLM Provider 호출 (Streaming)                          │
└────────────────────────────────────────────────────────┘
                    │
                    ▼
┌────────────────────────────────────────────────────────┐
│ 2. async_log_success_event (비동기)                    │
├────────────────────────────────────────────────────────┤
│ a. 토큰 사용량 증가 (기본)                              │
│    redis.incrby(f"usage:daily:{uid}:{date}")          │
│                                                        │
│ b. 모델별 사용량 증가 (Migration 004)                   │
│    if enable_model_transformation:                     │
│      redis.hincrby(f"model_tokens:{uid}:{period}")    │
│                                                        │
│ c. TTFT 측정 (Migration 005)                           │
│    model_config = get_model_config(model)             │
│    if model_config["enable_ttft_measurement"] AND     │
│       policy["enable_peak_detection"] AND             │
│       is_streaming:                                    │
│      ttft = response.created - start_time             │
│      redis.zadd(f"ttft:global:{minute}", {uuid:ttft}) │
│                                                        │
│ d. PEAK 상태 평가 (Migration 005)                      │
│    if model_config["enable_peak_detection"] AND       │
│       policy["enable_peak_detection"]:                │
│      evaluate_peak_state(uid, policy)                 │
│                                                        │
│ e. 로그 출력 (Vector → Kafka → ClickHouse)             │
└────────────────────────────────────────────────────────┘
```

---

## 정책 예시

### 예시 1: Engineering 팀 (모든 정책 활성)

```sql
INSERT INTO usage_policies (
  policy_name,

  -- 기본 제한
  use_daily_limit, daily_token_limit,
  over_limit_action, rpm_limit,

  -- 모델 변환
  enable_model_transformation,
  model_token_limits,
  transformation_chain,
  model_limit_period,

  -- PEAK 제어
  enable_peak_detection,
  peak_time_start, peak_time_end,
  ttft_percentile, ttft_enter_sec, ttft_exit_sec,
  daily_token_cap, peak_rpm_limit, min_ttft_samples
)
VALUES (
  'engineering_full',

  -- 기본 제한
  TRUE, 10000000,
  'RPM_THROTTLE', 12,

  -- 모델 변환
  TRUE,
  '{"claude-3-5-sonnet": 5000000, "gpt-4": 3000000, "claude-3-haiku": null}'::jsonb,
  '["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]'::jsonb,
  'daily',

  -- PEAK 제어
  TRUE,
  '15:00', '18:00',
  75, 5.0, 2.0,
  25000000, 25, 10
);
```

**동작**:
1. **모델 변환**: Sonnet 5M 초과 → GPT-4 → Haiku
2. **PEAK 제어**: 15-18시 + 토큰 25M 초과 + TTFT 높음 → RPM 25
3. **기본 제한**: 일일 10M 초과 → RPM 12

### 예시 2: Data Science 팀 (PEAK 비활성)

```sql
INSERT INTO usage_policies (
  policy_name,

  -- 기본 제한
  use_daily_limit, daily_token_limit,
  over_limit_action, rpm_limit,

  -- 모델 변환
  enable_model_transformation,
  model_token_limits,
  transformation_chain,
  model_limit_period,

  -- PEAK 제어
  enable_peak_detection
)
VALUES (
  'data_science_no_peak',

  -- 기본 제한
  TRUE, 50000000,
  'FALLBACK', 20,

  -- 모델 변환
  TRUE,
  '{"claude-3-opus": 30000000, "llama-3-70b": null}'::jsonb,
  '["claude-3-opus", "llama-3-70b"]'::jsonb,
  'weekly',

  -- PEAK 비활성
  FALSE  -- PEAK 제어 안 함
);
```

**동작**:
1. **모델 변환**: Opus 30M 초과 → Llama-3 (무제한)
2. **PEAK 제어**: 비활성 (TTFT 측정 안 함)
3. **기본 제한**: 주간 50M 초과 → Fallback

### 예시 3: 모델별 설정 (Redis)

```json
{
  "model_configs": {
    "claude-3-5-sonnet": {
      "enable_peak_detection": true,
      "enable_ttft_measurement": true,
      "model_type": "premium",
      "description": "비싸고 느림 → PEAK 필요"
    },
    "claude-3-haiku": {
      "enable_peak_detection": false,
      "enable_ttft_measurement": false,
      "model_type": "economy",
      "description": "저렴하고 빠름 → PEAK 불필요"
    },
    "gpt-4": {
      "enable_peak_detection": true,
      "enable_ttft_measurement": true,
      "model_type": "premium",
      "description": "비싸고 느림 → PEAK 필요"
    },
    "gpt-4o-mini": {
      "enable_peak_detection": false,
      "enable_ttft_measurement": false,
      "model_type": "economy",
      "description": "저렴하고 빠름 → PEAK 불필요"
    },
    "llama-3-70b": {
      "enable_peak_detection": false,
      "enable_ttft_measurement": false,
      "model_type": "local",
      "description": "로컬 모델 → PEAK 불필요"
    }
  }
}
```

---

## 정책 조합 매트릭스

| 모델 설정 (L1) | 사용자 정책 (L2) | TTFT 측정? | PEAK 체크? |
|----------------|-----------------|-----------|-----------|
| enable_peak: ✅ | enable_peak: ✅ | ✅ | ✅ |
| enable_peak: ✅ | enable_peak: ❌ | ❌ | ❌ |
| enable_peak: ❌ | enable_peak: ✅ | ❌ | ❌ |
| enable_peak: ❌ | enable_peak: ❌ | ❌ | ❌ |

**결론**: 모델(L1)과 사용자(L2) 둘 다 활성화되어야 작동 (AND 조건)

---

## 요약

### 3계층 정책

1. **Level 1 (모델별)**: PEAK 적용 여부, TTFT 측정 여부
2. **Level 2 (그룹/사용자)**: TTFT 임계값, RPM 제한, 시간대
3. **Level 3 (우선순위)**: Agent > Group > User > Default

### 3가지 정책

1. **기본 제한**: 정적 토큰/RPM 제한
2. **모델 변환**: 모델별 토큰 제한 + 변환 체인
3. **PEAK 제어**: TTFT 기반 동적 제어

### 독립 동작

- 각 정책은 독립적으로 활성화/비활성화 가능
- 모델 변환과 PEAK는 별개로 동작
- 모델별 설정(L1)과 사용자 정책(L2) 모두 활성화되어야 PEAK 작동
