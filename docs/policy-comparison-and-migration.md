# LiteLLM 정책 계승 분석 및 마이그레이션 가이드

> 작성일: 2026-04-14
>
> LiteLLM의 PEAK/NORMAL 정책과 현재 llm-gateway 시스템을 비교하고, 계승해야 할 부분을 정리한 문서입니다.

## 목차

1. [현재 시스템 vs LiteLLM 비교](#현재-시스템-vs-litellm-비교)
2. [핵심 차이점](#핵심-차이점)
3. [계승해야 할 정책](#계승해야-할-정책)
4. [수정 필요 사항](#수정-필요-사항)
5. [통합 아키텍처 제안](#통합-아키텍처-제안)
6. [마이그레이션 계획](#마이그레이션-계획)

---

## 현재 시스템 vs LiteLLM 비교

### 1. Rate Limiting 방식

| 항목 | 현재 llm-gateway | LiteLLM |
|------|-----------------|---------|
| **기본 방식** | 정적 토큰 제한 | **TTFT 기반 동적 PEAK/NORMAL** |
| **상태 개념** | 없음 (토큰 한도만) | NORMAL(무제한) ↔ PEAK(RPM 제한) |
| **시스템 부하 반영** | ❌ | ✅ **TTFT 측정으로 실시간 반영** |
| **평가 시점** | pre_call (동기) | **post_call (비동기, Zero latency)** |
| **조건 구조** | 토큰 한도 단일 조건 | **4-AND 조건** (시간+토큰+TTFT+샘플) |

**핵심 차이**: LiteLLM은 시스템 부하(TTFT)를 실시간 측정하여, 여유로울 때는 무제한, 부하 시에만 제한을 걸어 **사용자 경험을 최적화**합니다.

### 2. 정책 구조 비교

#### 현재 llm-gateway (custom_callback.py)
```json
{
  "daily_token_limit": 10000000,
  "over_limit_action": "RPM_THROTTLE",
  "rpm_limit": 12,
  "fallback_model": "claude-3-haiku",
  "model_token_limits": {"claude-3-5-sonnet": 5000000},
  "transformation_chain": ["claude-3-5-sonnet", "gpt-4"]
}
```

#### LiteLLM (rate_limit:config)
```json
{
  "enabled": true,
  "peak_time_start": "15:00",
  "peak_time_end": "18:00",
  "ttft_percentile": 75,
  "ttft_enter_sec": 5.0,
  "ttft_exit_sec": 2.0,
  "daily_token_cap": 25000000,
  "peak_rpm_limit": 25,
  "min_samples": 10
}
```

### 3. Redis 키 구조 비교

| 용도 | 현재 llm-gateway | LiteLLM |
|------|-----------------|---------|
| **일일 토큰** | `usage:daily:{uid}:{YYYYMMDD}` | `bucket:{uid}:{YYYY-MM-DD}` |
| **RPM 카운터** | `rpm:{uid}:{YYYYMMDDHHMM}` | `rpm:{uid}:{HHmm}` |
| **모델별 사용량** | `model_tokens:{uid}:{period}` (HASH) | ❌ 없음 |
| **TTFT 측정** | ❌ 없음 | `ttft:global:{YYYYMMDDHHmm}` (SORTED SET) |
| **상태 관리** | ❌ 없음 | `peak_state:{uid}` (STRING) |
| **정책** | `policy:daily_limit:{uid}` | `rate_limit:config` |
| **예약 정책** | ❌ 없음 | `rate_limit:config:pending` |

---

## 핵심 차이점

### 1. TTFT 기반 동적 상태 전환 ⭐⭐⭐

**LiteLLM의 핵심 철학**:
```
시스템 여유로움 (TTFT < 2초) → NORMAL 상태 → 무제한 사용
시스템 부하 (TTFT > 5초)      → PEAK 상태   → RPM 제한
```

**현재 시스템 문제점**:
- 시스템이 여유로워도 토큰 한도 초과하면 무조건 제한
- 실제 부하와 무관하게 정적으로 동작
- 사용자 경험 저하

**계승 가치**: ⭐⭐⭐ **매우 높음**
- 시스템 리소스 효율적 사용
- 부하 시에만 제한 → 사용자 만족도 향상
- 동적 적응으로 운영 자동화

### 2. 4-AND 조건 PEAK 진입 ⭐⭐⭐

**LiteLLM PEAK 진입 조건**:
```python
PEAK 진입 = (
    시간대 조건 AND       # 15:00 ~ 18:00 (업무시간)
    토큰 조건 AND         # bucket >= 25M
    TTFT 조건 AND         # p75 >= 5.0초
    최소 샘플 조건        # 샘플 >= 10개
)
```

**현재 시스템**:
```python
제한 = (토큰 한도 초과)  # 단일 조건
```

**장점**:
1. **오탐 방지**: 4가지 조건 모두 충족해야 제한 → 정상 사용자 보호
2. **시간대 제어**: 업무시간에만 집중 관리
3. **실제 부하 반영**: TTFT로 시스템 상태 확인
4. **통계적 신뢰성**: 최소 샘플 확보

**계승 가치**: ⭐⭐⭐ **매우 높음**

### 3. Zero Latency 설계 ⭐⭐

**LiteLLM**:
```
pre_call:  peak_state 읽기만 (< 1ms) → 요청 통과
post_call: TTFT 측정 + 상태 평가 (비동기) → 지연 없음
```

**현재 시스템**:
```
pre_call: 정책 조회 + 토큰 체크 + 모델 변환 (~5-10ms)
```

**계승 가치**: ⭐⭐ **높음**
- 응답 속도 개선
- TTFT 측정은 응답 후에만 가능

### 4. Hysteresis (히스테리시스) ⭐⭐

**LiteLLM**:
```
PEAK 진입: TTFT >= 5.0초
PEAK 해제: TTFT <= 2.0초  (← 다른 임계값!)
```

**효과**: 상태 진동(flapping) 방지
- TTFT가 4초일 때 진입/해제 반복하지 않음
- 안정적인 상태 유지

**계승 가치**: ⭐⭐ **높음**

### 5. 예약 정책 (Pending) ⭐

**LiteLLM**:
```
rate_limit:config         (현재 적용 중)
rate_limit:config:pending (다음 자정 적용)
```

**Admin 기능**:
- Save (next midnight): 자정 자동 적용
- Apply Now: 즉시 적용
- Cancel Scheduled: 예약 취소

**현재 시스템**: 정책 변경 시 즉시 적용만 가능

**계승 가치**: ⭐ **중간**
- 운영 편의성 향상
- 계획적 정책 변경

---

## 계승해야 할 정책

### Priority 1: 필수 계승 (시스템 동작 개선)

#### 1.1 TTFT 측정 및 기록 ⭐⭐⭐

**구현 내용**:
```python
# post_call에서 측정
async def async_log_success_event(...):
    # Streaming 요청만 측정
    if is_streaming:
        ttft = response_obj.created - start_time.timestamp()

        # Redis SORTED SET에 기록
        minute_key = f"ttft:global:{now.strftime('%Y%m%d%H%M')}"
        await redis.zadd(minute_key, {str(uuid.uuid4()): ttft})
        await redis.expire(minute_key, 120)  # 2분 TTL
```

**Redis 키**:
```
ttft:global:202604141530 → SORTED SET
  - score: TTFT 초
  - member: 고유 ID (UUID)
  - TTL: 120초
```

**P-tile 계산**:
```python
async def get_ttft_percentile(minute_key: str, percentile: int) -> float:
    scores = await redis.zrange(minute_key, 0, -1, withscores=True)
    if len(scores) < min_samples:
        return 0.0

    sorted_scores = sorted([s[1] for s in scores])
    index = int(len(sorted_scores) * percentile / 100)
    return sorted_scores[index]
```

#### 1.2 PEAK/NORMAL 상태 관리 ⭐⭐⭐

**Redis 키**:
```
peak_state:{user_id} → "PEAK" or 없음(NORMAL)
  - TTL: 24시간

peak_reason:{user_id} → JSON
  - 진입 시각, 토큰, TTFT 등
  - TTL: 24시간

peak_users → SET
  - 현재 PEAK 사용자 ID 집합
  - 자정 KST 삭제
```

**상태 전환 로직**:
```python
async def evaluate_peak_state(user_id: str, policy: dict):
    """SETNX 가드로 1분 1회만 평가"""
    eval_key = f"last_eval:{user_id}"
    if not await redis.set(eval_key, "1", nx=True, ex=60):
        return  # 이미 평가 중

    current_state = await redis.get(f"peak_state:{user_id}")

    if current_state != "PEAK":
        # NORMAL → PEAK 진입 평가
        if (
            in_peak_time_window(policy) and
            tokens_used >= policy["daily_token_cap"] and
            ttft_p >= policy["ttft_enter_sec"] and
            sample_count >= policy["min_samples"]
        ):
            await enter_peak(user_id, policy)
    else:
        # PEAK → NORMAL 해제 평가
        if ttft_p <= policy["ttft_exit_sec"]:
            await exit_peak(user_id)

        # Fallback EXIT: 저샘플 5분 연속
        if sample_count < policy["min_samples"]:
            await increment_low_sample_streak(user_id)
            if streak >= 5:
                await exit_peak(user_id)
```

#### 1.3 정책 평가 시점 이동 ⭐⭐

**기존 (pre_call)**:
```python
# 동기 평가 → 요청 지연
daily_limit = policy["daily_token_limit"]
if current_usage >= daily_limit:
    # 한도 체크
```

**변경 (post_call 비동기)**:
```python
# pre_call: 상태만 체크 (빠름)
peak_state = await redis.get(f"peak_state:{user_id}")
if peak_state == "PEAK":
    # RPM 체크만

# post_call: 토큰 누적 + 상태 평가 (비동기)
await redis.incrby(f"bucket:{user_id}:{today}", total_tokens)
await evaluate_peak_state(user_id, policy)  # 비동기
```

**효과**: pre_call 지연 < 1ms

### Priority 2: 선택적 계승 (운영 편의성)

#### 2.1 시간대 기반 제어 ⭐⭐

**정책 필드**:
```json
{
  "peak_time_start": "15:00",  // KST
  "peak_time_end": "18:00",    // KST
}
```

**검증 로직**:
```python
def in_peak_time_window(policy: dict) -> bool:
    start = policy["peak_time_start"]
    end = policy["peak_time_end"]

    if start == end:
        return True  # 24시간 활성

    now_kst = datetime.now(timezone(timedelta(hours=9)))
    current_time = now_kst.strftime("%H:%M")

    # 자정 넘김 지원 (22:00 ~ 02:00)
    if start > end:
        return current_time >= start or current_time < end
    else:
        return start <= current_time < end
```

**사용 사례**:
- 업무시간(9:00-18:00)에만 PEAK 평가
- 야간에는 자유롭게 사용

#### 2.2 예약 정책 (Pending) ⭐

**Redis 키**:
```
rate_limit:config         → 현재 정책
rate_limit:config:pending → 예약 정책
```

**자정 승격 로직**:
```python
async def _get_config(self, r):
    today = _today_kst()

    # 날짜 변경 감지
    if self._last_date and self._last_date != today:
        pending = await r.get("rate_limit:config:pending")
        if pending:
            await r.set("rate_limit:config", pending)
            await r.delete("rate_limit:config:pending")
            logger.info("Pending policy promoted to active")

    self._last_date = today
    return config
```

#### 2.3 Admin UI 강화 ⭐

**기능 추가**:
1. **PEAK 사용자 목록**: 현재 PEAK 상태인 사용자 표시
2. **정책 관리**:
   - Disable Policy: 전체 해제
   - Reset Policy: 기본값 복원
   - Save (pending): 자정 적용
   - Apply Now: 즉시 적용
3. **Release All Users**: PEAK 사용자 일괄 해제

---

## 수정 필요 사항

### A. Redis 키 통일 ⭐⭐

**문제점**: 키 형식 불일치
```
현재: usage:daily:{uid}:{YYYYMMDD}
LiteLLM: bucket:{uid}:{YYYY-MM-DD}

현재: rpm:{uid}:{YYYYMMDDHHMM}
LiteLLM: rpm:{uid}:{HHmm}
```

**권장 방향**:
1. **LiteLLM 형식 채택** (간결함)
2. 또는 **현재 형식 유지** (일관성)

**마이그레이션 방안**:
```python
# 점진적 마이그레이션
async def get_daily_usage(user_id: str, date: str):
    # 신규 형식 우선
    new_key = f"bucket:{user_id}:{date}"  # YYYY-MM-DD
    usage = await redis.get(new_key)

    if usage is None:
        # 구 형식 fallback
        old_key = f"usage:daily:{user_id}:{date.replace('-', '')}"
        usage = await redis.get(old_key)

        if usage:
            # 신규 키로 복사 (점진적 이전)
            await redis.set(new_key, usage)

    return int(usage) if usage else 0
```

### B. 정책 구조 통합 ⭐⭐⭐

**현재 문제**: 정책 필드가 분산
- `usage_policies` 테이블 (PostgreSQL)
- `policy:daily_limit:{uid}` (Redis)
- `rate_limit:config` (Redis)

**통합 제안**:
```sql
-- usage_policies에 TTFT 관련 컬럼 추가
ALTER TABLE usage_policies ADD COLUMN IF NOT EXISTS
  peak_time_start VARCHAR(5) DEFAULT '00:00',
  peak_time_end VARCHAR(5) DEFAULT '00:00',
  ttft_percentile INT DEFAULT 75,
  ttft_enter_sec FLOAT DEFAULT 5.0,
  ttft_exit_sec FLOAT DEFAULT 2.0,
  daily_token_cap BIGINT,  -- 기존 daily_token_limit과 통합 가능
  peak_rpm_limit INT,      -- 기존 rpm_limit과 통합 가능
  min_ttft_samples INT DEFAULT 10,
  enable_peak_detection BOOLEAN DEFAULT FALSE;
```

**Redis 캐시 통합**:
```python
policy = {
    # 기존 필드
    "daily_limit": 10000000,
    "mode": "RPM_THROTTLE",
    "rpm_limit": 12,
    "fallback_model": "claude-3-haiku",

    # Migration 004: 모델 변환
    "model_token_limits": {...},
    "transformation_chain": [...],

    # NEW: PEAK 정책
    "peak_time_start": "15:00",
    "peak_time_end": "18:00",
    "ttft_percentile": 75,
    "ttft_enter_sec": 5.0,
    "ttft_exit_sec": 2.0,
    "daily_token_cap": 25000000,
    "peak_rpm_limit": 25,
    "min_samples": 10,
    "enable_peak_detection": True,
}
```

### C. TTFT 측정 인프라 ⭐⭐⭐

**필요 작업**:

1. **Streaming 여부 감지**:
```python
async def async_log_success_event(...):
    # LiteLLM에서 streaming 여부 확인
    is_streaming = kwargs.get("stream", False)

    if is_streaming and hasattr(response_obj, "created"):
        ttft = response_obj.created - start_time.timestamp()
        await record_ttft(ttft)
```

2. **TTFT Redis 기록**:
```python
async def record_ttft(ttft: float):
    now = datetime.now(timezone.utc)
    minute_key = f"ttft:global:{now.strftime('%Y%m%d%H%M')}"

    # SORTED SET에 기록
    await redis_manager.redis.zadd(
        minute_key,
        {str(uuid.uuid4()): ttft}
    )
    await redis_manager.redis.expire(minute_key, 120)
```

3. **P-tile 계산 함수**:
```python
async def get_ttft_percentile(percentile: int, min_samples: int) -> Optional[float]:
    """이전 분의 TTFT p-tile 계산"""
    prev_minute = (datetime.now(timezone.utc) - timedelta(minutes=1))
    minute_key = f"ttft:global:{prev_minute.strftime('%Y%m%d%H%M')}"

    scores = await redis_manager.redis.zrange(minute_key, 0, -1, withscores=True)

    if len(scores) < min_samples:
        return None  # 샘플 부족

    sorted_scores = sorted([s[1] for s in scores])
    index = int(len(sorted_scores) * percentile / 100)

    return sorted_scores[index]
```

---

## 통합 아키텍처 제안

### 최종 요청 흐름

```
┌─────────────────────────────────────────────────────────┐
│  1. async_pre_call_hook (동기 경로 < 5ms)               │
├─────────────────────────────────────────────────────────┤
│  a. 인증 (JWT/API Key)                                  │
│  b. 정책 조회 (Redis 캐시)                              │
│  c. 모델 권한 체크                                       │
│  d. 모델 변환 (Migration 004)                           │
│  e. **PEAK 상태 체크** ← NEW                            │
│     - peak_state:{uid} 읽기                             │
│     - PEAK이면 RPM 체크 → 초과 시 429                   │
│  f. 일일 토큰 제한 체크 (기존)                           │
│     - bucket:{uid}:{date} 조회                          │
└─────────────────────────────────────────────────────────┘
              │ 통과
              ▼
┌─────────────────────────────────────────────────────────┐
│  LLM Provider 호출 (Streaming)                          │
└─────────────────────────────────────────────────────────┘
              │
              ▼
┌─────────────────────────────────────────────────────────┐
│  2. async_log_success_event (비동기 경로)               │
├─────────────────────────────────────────────────────────┤
│  a. 토큰 사용량 증가                                     │
│     - bucket:{uid}:{date} INCRBY                        │
│  b. 모델별 사용량 증가 (Migration 004)                   │
│     - model_tokens:{uid}:{period} HINCRBY               │
│  c. **TTFT 측정 + 기록** ← NEW                          │
│     - streaming만 측정                                   │
│     - ttft:global:{minute} ZADD                         │
│  d. **PEAK 상태 평가** ← NEW                            │
│     - SETNX 가드 (60초)                                 │
│     - 4-AND 조건 평가                                    │
│     - 상태 전환 (NORMAL ↔ PEAK)                         │
│  e. 로그 출력                                            │
└─────────────────────────────────────────────────────────┘
```

### 정책 우선순위 통합

```
1. Agent Policy (최우선)
   ├─ 기본 제한 (daily_limit, rpm)
   ├─ 모델 변환 (Migration 004)
   └─ PEAK 정책 (NEW)

2. Group Policy
   ├─ 계층적 상속
   └─ 모델 union

3. User Policy
   └─ 개인 예외

4. 시간대별 정책 (P2)
   └─ 동적 오버라이드
```

---

## 마이그레이션 계획

### Phase 1: TTFT 측정 인프라 (1-2주)

**목표**: TTFT 데이터 수집 시작

**작업**:
1. ✅ TTFT 측정 로직 추가 (post_call)
2. ✅ Redis SORTED SET 기록
3. ✅ P-tile 계산 함수
4. ✅ 모니터링 대시보드 (TTFT 분포 확인)

**검증**:
- TTFT 데이터 1주일 수집
- P75, P90, P95 분포 분석
- 적정 임계값 산출 (enter_sec, exit_sec)

**위험**: 없음 (읽기 전용, 기존 동작 영향 없음)

### Phase 2: PEAK 상태 관리 (2-3주)

**목표**: PEAK/NORMAL 상태 전환 로직 구현 (비활성 상태)

**작업**:
1. ✅ peak_state:{uid} 관리
2. ✅ 4-AND 조건 평가 로직
3. ✅ Hysteresis 구현
4. ✅ Fallback EXIT
5. ✅ Admin UI: PEAK 사용자 목록

**검증**:
- Dry-run 모드: 상태 변화만 로깅, 실제 차단 안 함
- 1주일 dry-run 후 정확도 확인
- 오탐률 < 5%

**롤백**: `enable_peak_detection=false`

### Phase 3: PEAK RPM 적용 (1주)

**목표**: PEAK 상태 사용자에게 RPM 제한 적용

**작업**:
1. ✅ pre_call에서 peak_state 체크
2. ✅ PEAK RPM 제한 적용
3. ✅ 에러 메시지 개선

**검증**:
- 소수 사용자 그룹에 먼저 적용 (A/B 테스트)
- 사용자 피드백 수집
- 점진적 롤아웃 (10% → 50% → 100%)

**롤백**: `enable_peak_detection=false`

### Phase 4: 정책 통합 및 Admin UI (2주)

**목표**: 정책 관리 UI 및 예약 기능

**작업**:
1. ✅ DB 스키마 확장 (TTFT 컬럼)
2. ✅ 예약 정책 (pending)
3. ✅ Admin UI 강화
   - Disable/Reset Policy
   - Save (pending) / Apply Now
   - Release All Users
4. ✅ Redis 키 통일 (점진적 마이그레이션)

**검증**:
- Admin 권한 테스트
- 예약 정책 자정 승격 테스트
- 기존 정책 호환성 테스트

### Phase 5: 모니터링 및 최적화 (지속)

**목표**: 운영 안정화

**작업**:
1. ✅ TTFT 임계값 튜닝
2. ✅ PEAK 진입/해제 로그 분석
3. ✅ 사용자 피드백 반영
4. ✅ 성능 최적화

**메트릭**:
- PEAK 진입률
- 평균 TTFT
- RPM 초과율
- 사용자 불만 건수

---

## 호환성 유지 전략

### 1. 기존 기능 100% 유지

**보장 사항**:
- ✅ 모델 변환 정책 (Migration 004) 유지
- ✅ 계층적 정책 (Agent > Group > User) 유지
- ✅ 시간대별 정책 (P2) 유지
- ✅ API 키 / JWT 인증 유지

### 2. 점진적 마이그레이션

**원칙**:
- 신규 기능은 기본 비활성 (`enable_peak_detection=false`)
- 기존 시스템과 병행 운영
- 롤백 가능한 구조

### 3. Fail-open 철학 유지

**Redis 장애 시**:
```python
try:
    peak_state = await redis.get(f"peak_state:{uid}")
except Exception as e:
    logger.error(f"Redis error: {e}")
    peak_state = None  # NORMAL 취급 (fail-open)
```

---

## 예상 효과

### 1. 사용자 경험 개선 ⭐⭐⭐

**Before (현재)**:
- 토큰 한도 초과 → 무조건 RPM 제한
- 시스템 여유로워도 제한 유지

**After (PEAK 정책)**:
- 시스템 여유로움 → 무제한 사용
- 부하 시에만 제한 → 불만 감소

### 2. 운영 자동화 ⭐⭐

**Before**:
- 수동으로 정책 조정
- 긴급 상황 대응 느림

**After**:
- TTFT 기반 자동 조정
- 시간대별 자동 제어
- 예약 정책으로 계획적 운영

### 3. 시스템 안정성 ⭐⭐⭐

**Before**:
- 정적 제한 → 부하 시 과부하 위험

**After**:
- 동적 제한 → 부하 조기 감지 및 제어
- 4-AND 조건 → 오탐 최소화

---

## 결론

LiteLLM의 PEAK/NORMAL 정책은 **시스템 부하를 실시간 반영**하여 사용자 경험과 시스템 안정성을 모두 개선하는 우수한 설계입니다.

**핵심 계승 포인트**:
1. ✅ **TTFT 기반 동적 상태 전환** (최우선)
2. ✅ **4-AND 조건 PEAK 진입** (오탐 방지)
3. ✅ **Zero Latency 설계** (post_call 평가)
4. ✅ **Hysteresis** (상태 안정화)
5. ✅ **시간대 제어** (운영 편의성)

**마이그레이션 전략**:
- 점진적 4단계 마이그레이션 (3-4개월)
- 기존 기능 100% 유지
- Dry-run 모드로 안전 검증
- 롤백 가능한 구조

**예상 효과**:
- 사용자 만족도 향상
- 운영 자동화
- 시스템 안정성 개선
