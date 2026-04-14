# ERD 및 PEAK/NORMAL 정책 통합 설계

> 작성일: 2026-04-14
>
> 현재 ERD 구조와 Migration 005 (PEAK/NORMAL 정책) 추가를 위한 변경사항

## 목차

1. [현재 ERD 구조](#현재-erd-구조)
2. [Migration 005 변경사항](#migration-005-변경사항)
3. [Redis 키 구조 변경](#redis-키-구조-변경)
4. [통합 후 ERD](#통합-후-erd)
5. [데이터 흐름](#데이터-흐름)

---

## 현재 ERD 구조

### 핵심 테이블 (Migration 001-004 반영)

```
┌─────────────────────────────────────────────────────────────┐
│ usage_policies (정책)                                        │
├─────────────────────────────────────────────────────────────┤
│ id                           SERIAL PRIMARY KEY              │
│ policy_name                  VARCHAR(100) UNIQUE NOT NULL    │
│ use_daily_limit              BOOLEAN DEFAULT FALSE           │
│ daily_token_limit            BIGINT DEFAULT 0                │
│ use_monthly_limit            BOOLEAN DEFAULT FALSE           │
│ monthly_token_limit          BIGINT DEFAULT 0                │
│ over_limit_action            VARCHAR(20)                     │
│   CHECK IN ('BLOCK', 'FALLBACK', 'RPM_THROTTLE')            │
│ fallback_model               VARCHAR(100)                    │
│                                                              │
│ -- Migration 003: RPM                                        │
│ rpm_limit                    INT DEFAULT 12                  │
│ auto_apply_to_members        BOOLEAN DEFAULT FALSE           │
│                                                              │
│ -- Migration 004: Model Transformation                       │
│ model_token_limits           JSONB DEFAULT '{}'              │
│ transformation_chain         JSONB DEFAULT '[]'              │
│ model_limit_period           VARCHAR(20) DEFAULT 'daily'     │
│   CHECK IN ('daily', 'weekly', 'monthly')                   │
│ enable_model_transformation  BOOLEAN DEFAULT FALSE           │
│                                                              │
│ created_at                   TIMESTAMP DEFAULT NOW()         │
│ updated_at                   TIMESTAMP DEFAULT NOW()         │
└─────────────────────────────────────────────────────────────┘
                               │
                               │ 1:N
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ groups (계층적 그룹)                                          │
├─────────────────────────────────────────────────────────────┤
│ id                           UUID PRIMARY KEY                │
│ group_name                   VARCHAR(100) NOT NULL           │
│ parent_group_id              UUID → groups(id) RESTRICT      │
│ depth_level                  INT DEFAULT 0 CHECK (0-4)       │
│ description                  TEXT                            │
│ policy_id                    INT → usage_policies(id)        │
│ allowed_models               JSONB DEFAULT '[]'              │
│ allowed_routes               JSONB DEFAULT '[]'              │
│ is_active                    BOOLEAN DEFAULT TRUE            │
│ created_at                   TIMESTAMP                       │
│ updated_at                   TIMESTAMP                       │
│                                                              │
│ UNIQUE (group_name, parent_group_id)                         │
└─────────────────────────────────────────────────────────────┘
                               │
                               │ 1:N
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ users (사용자)                                                │
├─────────────────────────────────────────────────────────────┤
│ id                           VARCHAR(255) PRIMARY KEY        │
│ group_id                     UUID → groups(id)               │
│ user_policy_id               INT → usage_policies(id)        │
│ api_key_hash                 VARCHAR(64) UNIQUE              │
│ role                         VARCHAR(20) DEFAULT 'user'      │
│   CHECK IN ('user', 'team_admin', 'sys_admin')              │
│ email                        VARCHAR(255)                    │
│ name                         VARCHAR(255)                    │
│ is_active                    BOOLEAN DEFAULT TRUE            │
│ created_at                   TIMESTAMP                       │
│ updated_at                   TIMESTAMP                       │
└─────────────────────────────────────────────────────────────┘
                               │
                               │ 1:N
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ token_usage_logs (사용 로그)                                  │
├─────────────────────────────────────────────────────────────┤
│ id                           BIGSERIAL PRIMARY KEY           │
│ user_id                      VARCHAR(255) → users(id)        │
│ group_id                     UUID (Immutable)                │
│ model                        VARCHAR(100)                    │
│ prompt_tokens                INT                             │
│ completion_tokens            INT                             │
│ total_tokens                 INT                             │
│ created_at                   TIMESTAMP                       │
│ date                         DATE (Indexed)                  │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│ agents (에이전트)                                             │
├─────────────────────────────────────────────────────────────┤
│ id                           UUID PRIMARY KEY                │
│ agent_name                   VARCHAR(100) NOT NULL           │
│ agent_type                   VARCHAR(50)                     │
│   CHECK IN ('internal_model_agent', 'external_model_agent') │
│ policy_id                    INT → usage_policies(id)        │
│ description                  TEXT                            │
│ is_active                    BOOLEAN DEFAULT TRUE            │
│ created_at                   TIMESTAMP                       │
│ updated_at                   TIMESTAMP                       │
└─────────────────────────────────────────────────────────────┘
                               │
                               │ N:M
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ user_agents (사용자-에이전트 매핑)                             │
├─────────────────────────────────────────────────────────────┤
│ user_id                      VARCHAR(255) → users(id)        │
│ agent_id                     UUID → agents(id)               │
│ assigned_at                  TIMESTAMP DEFAULT NOW()         │
│ PRIMARY KEY (user_id, agent_id)                              │
└─────────────────────────────────────────────────────────────┘
```

### 정책 우선순위 (현재)

```
Agent Policy (최우선)
  ↓
Group Policy (계층적 상속)
  ↓
User Policy
  ↓
Default (환경변수)
```

---

## Migration 005 변경사항

### 1. usage_policies 테이블 확장

**추가할 컬럼** (PEAK/NORMAL 정책):

```sql
-- PEAK 시간대 제어
peak_time_start              VARCHAR(5) DEFAULT '00:00'
  -- KST 기준 PEAK 평가 시작 시각 (HH:MM)
  -- '00:00'이면 비활성 (24시간 허용)

peak_time_end                VARCHAR(5) DEFAULT '00:00'
  -- KST 기준 PEAK 평가 종료 시각
  -- start == end면 시간 조건 비활성

-- TTFT 임계값
ttft_percentile              INT DEFAULT 75
  -- TTFT 백분위수 (0-100)

ttft_enter_sec               FLOAT DEFAULT 5.0
  -- PEAK 진입 TTFT 임계값 (초)
  -- p-tile >= 이 값이면 PEAK 후보

ttft_exit_sec                FLOAT DEFAULT 2.0
  -- PEAK 해제 TTFT 임계값 (초)
  -- p-tile <= 이 값이면 PEAK 해제
  -- enter_sec보다 작아야 함 (Hysteresis)

-- 토큰 제한
daily_token_cap              BIGINT
  -- PEAK 후보가 되기 위한 일일 토큰 임계값
  -- daily_token_limit과 다름:
  --   daily_token_cap: PEAK 진입 조건
  --   daily_token_limit: 완전 차단 조건

-- PEAK RPM 제한
peak_rpm_limit               INT DEFAULT 25
  -- PEAK 상태 사용자의 분당 요청 제한
  -- rpm_limit과 다름:
  --   peak_rpm_limit: PEAK 시 제한
  --   rpm_limit: 일반 RPM_THROTTLE 시 제한

-- 최소 샘플 수
min_ttft_samples             INT DEFAULT 10
  -- TTFT p-tile 계산 최소 샘플 수
  -- 부족하면 평가 스킵

-- PEAK 정책 활성화
enable_peak_detection        BOOLEAN DEFAULT FALSE
  -- PEAK/NORMAL 정책 활성화 여부
  -- false면 기존 정적 제한만 사용

-- 제약 조건
CHECK (ttft_exit_sec < ttft_enter_sec)  -- Hysteresis
CHECK (ttft_percentile >= 0 AND ttft_percentile <= 100)
CHECK (peak_rpm_limit >= 1)
CHECK (min_ttft_samples >= 1)
```

### 2. 통합 정책 구조

**변경 후 usage_policies 컬럼 구조**:

```
[기본 제한]
├─ daily_token_limit         (완전 차단 임계값)
├─ monthly_token_limit
├─ over_limit_action         (BLOCK/FALLBACK/RPM_THROTTLE)
├─ fallback_model
└─ rpm_limit                 (일반 RPM 제한)

[모델 변환 (Migration 004)]
├─ model_token_limits        (모델별 토큰 제한)
├─ transformation_chain      (변환 체인)
├─ model_limit_period        (daily/weekly/monthly)
└─ enable_model_transformation

[PEAK 정책 (Migration 005)] ← NEW
├─ peak_time_start           (시간대)
├─ peak_time_end
├─ ttft_percentile           (TTFT 설정)
├─ ttft_enter_sec
├─ ttft_exit_sec
├─ daily_token_cap           (PEAK 조건)
├─ peak_rpm_limit
├─ min_ttft_samples
└─ enable_peak_detection     (활성화)
```

### 3. 관계 변화

**변경 없음**: 테이블 간 관계는 유지
- 컬럼만 추가 (backward compatible)
- 기존 정책 동작 100% 유지

---

## Redis 키 구조 변경

### 현재 Redis 키 (Migration 001-004)

```
[인증]
auth:api_key:{hash}                      → user_id (TTL: 5분)

[정책]
policy:daily_limit:{user_id}             → JSON (TTL: 10분)
policy:team:{team_id}                    → JSON (TTL: 10분)
policy:schedule:agent:{agent_id}         → JSON (영구)
policy:schedule:team:{team_id}           → JSON (영구)

[일일 토큰]
usage:daily:{user_id}:{YYYYMMDD}         → INT (자정+stagger)

[모델별 토큰 (Migration 004)]
model_tokens:{user_id}:{period_key}      → HASH
  - claude-3-5-sonnet: tokens
  - gpt-4: tokens
  - TTL: period별 (2-32일)

[RPM]
rpm:{user_id}:{YYYYMMDDHHMM}             → INT (TTL: 60초)

[세션]
session:{user_id}:{fingerprint}          → session_id (TTL: 24시간)
session_verify:{session_id}              → user_id (TTL: 24시간)

[락]
lock:{원본_키}                            → UUID (TTL: 5초)
```

### 추가할 Redis 키 (Migration 005)

```
[TTFT 측정] ← NEW
ttft:global:{YYYYMMDDHHmm}               → SORTED SET
  - score: TTFT (초)
  - member: UUID (요청 고유 ID)
  - TTL: 120초 (2분)

[PEAK 상태] ← NEW
peak_state:{user_id}                     → "PEAK" or None
  - "PEAK": PEAK 상태
  - None/없음: NORMAL 상태
  - TTL: 24시간

peak_reason:{user_id}                    → JSON
  - 진입 시각, 토큰, TTFT, 이유 등
  - TTL: 24시간

peak_users                               → SET
  - 현재 PEAK 사용자 ID 집합
  - 자정 KST 삭제

[평가 가드] ← NEW
last_eval:{user_id}                      → "1"
  - SETNX 가드 (중복 평가 방지)
  - TTL: 60초

low_sample_streak:{user_id}              → INT
  - 저샘플 연속 횟수 (fallback exit용)
  - TTL: 600초 (10분)

[글로벌 정책] ← NEW (기존 분산 정책 통합)
rate_limit:config                        → JSON
  - 전역 PEAK 정책 설정
  - enabled, peak_time, ttft, limits 등
  - TTL: 영구

rate_limit:config:pending                → JSON
  - 예약 정책 (다음 자정 적용)
  - TTL: 영구
```

### Redis 키 명명 규칙 변경 제안

**현재 문제**:
- 두 가지 형식 혼재
  - llm-gateway: `usage:daily:{uid}:{YYYYMMDD}`
  - LiteLLM: `bucket:{uid}:{YYYY-MM-DD}`

**통일 방안 (Option A)**: LiteLLM 형식 채택
```
변경:
  usage:daily:{uid}:{YYYYMMDD}
  → bucket:{uid}:{YYYY-MM-DD}

  rpm:{uid}:{YYYYMMDDHHMM}
  → rpm:{uid}:{HHmm}

장점: 간결, LiteLLM 호환
단점: 기존 키 마이그레이션 필요
```

**통일 방안 (Option B)**: 현재 형식 유지
```
유지:
  usage:daily:{uid}:{YYYYMMDD}
  rpm:{uid}:{YYYYMMDDHHMM}

새로 추가:
  ttft:global:{YYYYMMDDHHmm}
  peak_state:{uid}

장점: 마이그레이션 불필요
단점: 두 형식 혼재
```

**권장**: **Option B (현재 형식 유지)**
- 마이그레이션 위험 없음
- 기존 시스템 안정성 유지
- 신규 키만 추가

---

## 통합 후 ERD

### usage_policies 테이블 (최종)

```
┌────────────────────────────────────────────────────────────────┐
│ usage_policies (통합 정책)                                       │
├────────────────────────────────────────────────────────────────┤
│ id                           SERIAL PRIMARY KEY                 │
│ policy_name                  VARCHAR(100) UNIQUE NOT NULL       │
│                                                                 │
│ ┌─ 기본 제한 ────────────────────────────────────────────────┐ │
│ │ use_daily_limit              BOOLEAN DEFAULT FALSE          │ │
│ │ daily_token_limit            BIGINT DEFAULT 0               │ │
│ │ use_monthly_limit            BOOLEAN DEFAULT FALSE          │ │
│ │ monthly_token_limit          BIGINT DEFAULT 0               │ │
│ │ over_limit_action            VARCHAR(20)                    │ │
│ │   CHECK IN ('BLOCK', 'FALLBACK', 'RPM_THROTTLE')           │ │
│ │ fallback_model               VARCHAR(100)                   │ │
│ │ rpm_limit                    INT DEFAULT 12                 │ │
│ │ auto_apply_to_members        BOOLEAN DEFAULT FALSE          │ │
│ └────────────────────────────────────────────────────────────┘ │
│                                                                 │
│ ┌─ 모델 변환 (Migration 004) ───────────────────────────────┐ │
│ │ model_token_limits           JSONB DEFAULT '{}'            │ │
│ │ transformation_chain         JSONB DEFAULT '[]'            │ │
│ │ model_limit_period           VARCHAR(20) DEFAULT 'daily'   │ │
│ │   CHECK IN ('daily', 'weekly', 'monthly')                 │ │
│ │ enable_model_transformation  BOOLEAN DEFAULT FALSE         │ │
│ └────────────────────────────────────────────────────────────┘ │
│                                                                 │
│ ┌─ PEAK 정책 (Migration 005) ← NEW ──────────────────────────┐ │
│ │ peak_time_start              VARCHAR(5) DEFAULT '00:00'    │ │
│ │ peak_time_end                VARCHAR(5) DEFAULT '00:00'    │ │
│ │ ttft_percentile              INT DEFAULT 75                │ │
│ │ ttft_enter_sec               FLOAT DEFAULT 5.0             │ │
│ │ ttft_exit_sec                FLOAT DEFAULT 2.0             │ │
│ │ daily_token_cap              BIGINT                        │ │
│ │ peak_rpm_limit               INT DEFAULT 25                │ │
│ │ min_ttft_samples             INT DEFAULT 10                │ │
│ │ enable_peak_detection        BOOLEAN DEFAULT FALSE         │ │
│ │                                                            │ │
│ │ CHECK (ttft_exit_sec < ttft_enter_sec)                    │ │
│ │ CHECK (ttft_percentile >= 0 AND ttft_percentile <= 100)   │ │
│ │ CHECK (peak_rpm_limit >= 1)                               │ │
│ │ CHECK (min_ttft_samples >= 1)                             │ │
│ └────────────────────────────────────────────────────────────┘ │
│                                                                 │
│ created_at                   TIMESTAMP DEFAULT NOW()            │
│ updated_at                   TIMESTAMP DEFAULT NOW()            │
└────────────────────────────────────────────────────────────────┘
```

### 정책 적용 우선순위 (변경 없음)

```
Agent Policy
  ├─ 기본 제한
  ├─ 모델 변환
  └─ PEAK 정책 ← NEW
       ↓
Group Policy (계층적)
  ├─ 기본 제한
  ├─ 모델 변환
  └─ PEAK 정책 ← NEW
       ↓
User Policy
  ├─ 기본 제한
  ├─ 모델 변환
  └─ PEAK 정책 ← NEW
       ↓
Default
```

---

## 데이터 흐름

### 요청 처리 흐름 (통합 후)

```
┌────────────────────────────────────────────────────────────┐
│ 1. async_pre_call_hook (동기 경로 < 5ms)                   │
├────────────────────────────────────────────────────────────┤
│ a. 인증 (JWT/API Key)                                      │
│ b. 정책 조회 (Redis 캐시)                                  │
│    - 기본 제한 + 모델 변환 + PEAK 정책 통합                │
│ c. 모델 권한 체크                                          │
│ d. 모델 변환 (Migration 004)                               │
│    - model_token_limits 확인                               │
│    - transformation_chain 적용                             │
│                                                            │
│ e. PEAK 상태 체크 ← NEW                                    │
│    if enable_peak_detection:                               │
│      peak_state = redis.get(f"peak_state:{uid}")          │
│      if peak_state == "PEAK":                             │
│        # RPM 체크 (peak_rpm_limit)                        │
│        rpm_count = redis.incr(f"rpm:{uid}:{minute}")      │
│        if rpm_count > peak_rpm_limit:                     │
│          raise 429 "시스템 혼잡"                           │
│                                                            │
│ f. 일일 토큰 제한 체크 (기존)                               │
│    usage = redis.get(f"usage:daily:{uid}:{date}")         │
│    if usage >= daily_token_limit:                         │
│      if over_limit_action == "BLOCK": raise 429           │
│      elif over_limit_action == "RPM_THROTTLE":            │
│        # RPM 체크 (rpm_limit)                             │
└────────────────────────────────────────────────────────────┘
                    │ 통과
                    ▼
┌────────────────────────────────────────────────────────────┐
│ LLM Provider 호출 (Streaming)                              │
└────────────────────────────────────────────────────────────┘
                    │
                    ▼
┌────────────────────────────────────────────────────────────┐
│ 2. async_log_success_event (비동기 경로)                   │
├────────────────────────────────────────────────────────────┤
│ a. 토큰 사용량 증가 (기존)                                  │
│    redis.incrby(f"usage:daily:{uid}:{date}", tokens)      │
│                                                            │
│ b. 모델별 사용량 증가 (Migration 004)                       │
│    redis.hincrby(f"model_tokens:{uid}:{period}",          │
│                  model, tokens)                           │
│                                                            │
│ c. TTFT 측정 + 기록 ← NEW                                  │
│    if enable_peak_detection and is_streaming:             │
│      ttft = response.created - start_time                 │
│      minute = now.strftime("%Y%m%d%H%M")                  │
│      redis.zadd(f"ttft:global:{minute}",                  │
│                 {uuid: ttft})                             │
│      redis.expire(f"ttft:global:{minute}", 120)           │
│                                                            │
│ d. PEAK 상태 평가 ← NEW                                    │
│    if enable_peak_detection:                              │
│      # SETNX 가드 (60초에 1회만)                           │
│      if redis.set(f"last_eval:{uid}", "1",                │
│                   nx=True, ex=60):                        │
│        await evaluate_peak_state(uid, policy)             │
│                                                            │
│ e. 로그 출력 (Vector → Kafka → ClickHouse)                 │
└────────────────────────────────────────────────────────────┘
```

### PEAK 상태 평가 로직 (새로 추가)

```python
async def evaluate_peak_state(user_id, policy):
    """1분에 1회만 실행 (SETNX 가드)"""

    # 현재 상태 조회
    current_state = await redis.get(f"peak_state:{user_id}")
    is_peak = (current_state == "PEAK")

    # 이전 분의 TTFT p-tile 계산
    prev_minute = (now - timedelta(minutes=1)).strftime("%Y%m%d%H%M")
    ttft_key = f"ttft:global:{prev_minute}"
    ttft_p = await get_ttft_percentile(ttft_key, policy["ttft_percentile"])

    # 샘플 수 확인
    sample_count = await redis.zcard(ttft_key)

    if not is_peak:
        # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
        # NORMAL → PEAK 진입 평가 (4-AND 조건)
        # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

        # 조건 1: 시간대
        in_time_window = check_peak_time_window(
            policy["peak_time_start"],
            policy["peak_time_end"]
        )

        # 조건 2: 토큰 사용량
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        tokens_used = int(await redis.get(f"usage:daily:{user_id}:{today}") or 0)
        tokens_exceeded = tokens_used >= policy["daily_token_cap"]

        # 조건 3: TTFT
        ttft_high = (ttft_p and ttft_p >= policy["ttft_enter_sec"])

        # 조건 4: 최소 샘플
        enough_samples = (sample_count >= policy["min_ttft_samples"])

        # 4-AND
        if (in_time_window and tokens_exceeded and
            ttft_high and enough_samples):

            # PEAK 진입
            await redis.set(f"peak_state:{user_id}", "PEAK", ex=86400)
            await redis.sadd("peak_users", user_id)
            await redis.set(
                f"peak_reason:{user_id}",
                json.dumps({
                    "entered_at": now.isoformat(),
                    "tokens": tokens_used,
                    "ttft_p": ttft_p,
                    "reason": "4-AND条件満たした"
                }),
                ex=86400
            )

            logger.info(
                f"PEAK_ENTER user={user_id} ttft_p{policy['ttft_percentile']}="
                f"{ttft_p:.3f} daily_tokens={tokens_used} minute={prev_minute}"
            )

    else:
        # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
        # PEAK → NORMAL 해제 평가 (TTFT 조건만)
        # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

        # TTFT 개선되면 즉시 해제
        if ttft_p and ttft_p <= policy["ttft_exit_sec"]:
            await exit_peak(user_id)
            logger.info(
                f"PEAK_EXIT user={user_id} ttft_p{policy['ttft_percentile']}="
                f"{ttft_p:.3f} minute={prev_minute}"
            )

        # Fallback EXIT: 저샘플 5분 연속
        elif sample_count < policy["min_ttft_samples"]:
            streak = await redis.incr(f"low_sample_streak:{user_id}")
            await redis.expire(f"low_sample_streak:{user_id}", 600)

            if streak >= 5:
                await exit_peak(user_id)
                logger.info(
                    f"PEAK_EXIT user={user_id} reason=low_sample_5min "
                    f"minute={prev_minute}"
                )
        else:
            # 저샘플 아니면 streak 리셋
            await redis.delete(f"low_sample_streak:{user_id}")


async def exit_peak(user_id):
    """PEAK 해제"""
    await redis.delete(f"peak_state:{user_id}")
    await redis.delete(f"peak_reason:{user_id}")
    await redis.delete(f"low_sample_streak:{user_id}")
    await redis.srem("peak_users", user_id)
```

---

## 변경 요약

### 1. PostgreSQL (Migration 005)

**테이블**: `usage_policies` 컬럼 9개 추가
- peak_time_start/end (시간대)
- ttft_percentile/enter_sec/exit_sec (TTFT)
- daily_token_cap (토큰 조건)
- peak_rpm_limit (RPM)
- min_ttft_samples (샘플)
- enable_peak_detection (활성화)

**제약 조건**:
- ttft_exit_sec < ttft_enter_sec
- ttft_percentile: 0-100
- peak_rpm_limit >= 1
- min_ttft_samples >= 1

### 2. Redis (신규 키 6개)

**TTFT 측정**:
- `ttft:global:{minute}` → SORTED SET (TTL: 120초)

**PEAK 상태**:
- `peak_state:{uid}` → "PEAK" or None (TTL: 24시간)
- `peak_reason:{uid}` → JSON (TTL: 24시간)
- `peak_users` → SET (자정 삭제)

**평가 제어**:
- `last_eval:{uid}` → "1" (TTL: 60초)
- `low_sample_streak:{uid}` → INT (TTL: 600초)

**글로벌 정책**:
- `rate_limit:config` → JSON (영구)
- `rate_limit:config:pending` → JSON (영구)

### 3. 코드 변경

**custom_callback.py**:
- `async_pre_call_hook`: PEAK 상태 체크 추가 (e 단계)
- `async_log_success_event`: TTFT 측정 + 평가 추가 (c, d 단계)
- `evaluate_peak_state()` 함수 추가
- `get_ttft_percentile()` 함수 추가

**database.py**:
- `get_user_policy()`: 9개 컬럼 추가 조회

### 4. Backward Compatibility

✅ **100% 호환**:
- `enable_peak_detection=false` (기본값) → 기존 동작
- 기존 정책 필드 그대로 유지
- Redis 키 추가만 (기존 키 변경 없음)
- 점진적 롤아웃 가능
