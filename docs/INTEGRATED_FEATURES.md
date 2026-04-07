# Enterprise LLM Gateway - Integrated Features Guide

> V2 + CodeMate Best Practices
> 작성일: 2026-04-06

---

## 📋 목차

1. [통합 개요](#통합-개요)
2. [Auth Service (SSO + Web UI)](#auth-service-sso--web-ui)
3. [RPM Throttling 모드](#rpm-throttling-모드)
4. [API Discovery (api.json)](#api-discovery-apijson)
5. [K8s 배포](#k8s-배포)
6. [사용 가이드](#사용-가이드)
7. [마이그레이션 가이드](#마이그레이션-가이드)

---

## 통합 개요

### 기존 V2 설계에서 추가된 기능

| 기능 | 출처 | 설명 |
|------|------|------|
| **Auth Service** | CodeMate | SSO 인증 + 웹 UI + API 키 관리 |
| **RPM Throttling** | CodeMate | 한도 초과 시 분당 N회 제한 (BLOCK 대신) |
| **api.json** | CodeMate | 모델 디스커버리 (opencode CLI 연동) |
| **Admin UI** | CodeMate | Rate Limit 정책 관리 웹 페이지 |
| **K8s 배포** | CodeMate | Production-ready K8s YAML |

### 기존 V2에서 유지된 기능

| 기능 | 설명 |
|------|------|
| **Hierarchical Policy** | Global → Team → User 3단계 정책 |
| **Cold Start + Distributed Lock** | Redis 키 없을 때 PostgreSQL 조회 (경쟁 조건 방지) |
| **Staggered Expiration** | 자정 Thundering Herd 방지 (1시간 분산) |
| **Warmup Cron** | 23:50 실행, 6000-8000명 5분 내 완료 |
| **Stdout → Vector → Kafka** | 대규모 로깅 파이프라인 |
| **FALLBACK 모드** | 저렴한 모델로 자동 전환 |

### 전체 아키텍처

```
┌──────────────────────────────────────────────────────────────────┐
│                     사용자 (브라우저/CLI)                           │
└────────────┬────────────────────────┬───────────────────────────┘
             │                        │
      SSO 로그인                    API 호출
             │                        │
             ▼                        ▼
    ┌─────────────────┐      ┌─────────────────┐
    │  Auth Service   │      │  LiteLLM Proxy  │
    │  (FastAPI)      │──────│  (V2 Enhanced)  │
    │                 │ API  │                 │
    │  - SSO 연동     │      │  - Callback V2   │
    │  - 키 발급      │      │  - RPM/FALLBACK │
    │  - Admin UI     │      │  - Cold Start   │
    └────┬────────────┘      └────┬────────────┘
         │                        │
         ├────────────────────────┤
         │                        │
         ▼                        ▼
    ┌─────────┐            ┌──────────┐
    │  Redis  │            │PostgreSQL│
    │         │            │          │
    │ Session │            │ Users    │
    │ Policy  │            │ Policies │
    │ Tokens  │            │ Logs     │
    └─────────┘            └──────────┘
                                 │
                                 ▼
                           ┌──────────┐
                           │  Vector  │
                           │  Kafka   │
                           │ClickHouse│
                           └──────────┘
```

---

## Auth Service (SSO + Web UI)

### 기능

**SSO 인증:**
- OIDC (OpenID Connect) 지원
- SAML 지원 (확장 가능)
- Mock SSO (개발/테스트용)

**웹 UI:**
- 대시보드: 현재 사용량 + 정책 확인
- API 키 관리: 생성/조회/삭제
- 사용량 통계: 일별/월별 조회
- Admin 패널: Rate Limit 정책 관리 (proxy_admin 전용)

### 설치 및 실행

**로컬 개발:**

```bash
cd auth_service

# 의존성 설치
pip install -r requirements.txt
# fastapi, uvicorn, redis, httpx, pydantic, pydantic-settings, python-multipart

# 환경변수 설정
export SSO_MOCK=true  # Mock SSO 사용
export REDIS_URL=redis://localhost:6379
export LITELLM_PROXY_URL=http://localhost:4000
export LITELLM_MASTER_KEY=sk-your-master-key
export SESSION_SECRET=$(openssl rand -hex 32)

# 실행 (모듈화된 구조)
python -m auth_service.app
# → http://localhost:8000
```

**모듈 구조:**
```
auth_service/
├── config.py           # Pydantic Settings
├── models/             # Data validation
│   ├── user.py
│   └── policy.py
├── services/           # Business logic
│   ├── session.py
│   ├── litellm_client.py
│   └── sso.py
├── routers/            # HTTP endpoints
│   ├── auth.py         # SSO login/logout
│   ├── dashboard.py    # Landing & dashboard
│   ├── keys.py         # API key management
│   └── admin.py        # Admin panel
├── utils/              # Shared utilities
│   └── redis_client.py
├── dependencies.py     # FastAPI dependencies
└── app.py              # Main application
```

**Docker Compose:**

```yaml
services:
  auth-service:
    build: ./auth_service
    ports:
      - "8000:8000"
    environment:
      - SSO_MOCK=true
      - REDIS_URL=redis://redis:6379
      - LITELLM_PROXY_URL=http://litellm:4000
      - LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY}
      - SESSION_SECRET=${SESSION_SECRET}
    depends_on:
      - redis
      - litellm
```

**Kubernetes:**

```bash
# k8s/ 디렉토리 참조
kubectl apply -f k8s/auth-service.yaml
```

### 사용 흐름

**1. 웹 로그인:**

```
사용자 → https://auth.company.com
       → SSO 리다이렉트
       → 인증 완료
       → 대시보드
```

**2. API 키 발급:**

```
대시보드 → API 키 관리
        → "Create New Key" 버튼
        → 별칭 입력
        → sk-... 키 발급 (1회만 표시)
```

**3. API 호출:**

```bash
curl https://api.company.com/v1/chat/completions \
  -H "Authorization: Bearer sk-..." \
  -d '{"model": "claude-3-5-sonnet-20241022", ...}'
```

**4. Admin: 정책 변경:**

```
Admin 로그인 (proxy_admin 역할)
→ Admin Panel
→ Daily Token Bucket: 8000000 입력
→ RPM Limit: 15 입력
→ "Apply Now" 또는 "Schedule for Midnight"
```

### 환경변수

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `ENVIRONMENT` | dev / production | dev |
| `SSO_MOCK` | Mock SSO 사용 여부 | false |
| `REDIS_URL` | Redis 연결 문자열 | redis://localhost:6379 |
| `LITELLM_PROXY_URL` | LiteLLM 내부 URL | http://localhost:4000 |
| `LITELLM_PUBLIC_URL` | LiteLLM 외부 URL | LITELLM_PROXY_URL |
| `LITELLM_MASTER_KEY` | LiteLLM 관리자 키 | 필수 |
| `SESSION_SECRET` | 세션 서명 키 | 필수 (랜덤 생성) |
| `AUTH_SERVICE_URL` | Auth Service 외부 URL | http://localhost:8000 |
| `SESSION_TTL` | 세션 유효기간 (초) | 3600 |
| `SSO_AUTHORIZE_URL` | OIDC Authorize URL | - |
| `SSO_CLIENT_ID` | OIDC Client ID | - |
| `SSO_CLIENT_SECRET` | OIDC Client Secret | - |

---

## RPM Throttling 모드

### 개념

기존 V2는 한도 초과 시 **BLOCK (429)** 또는 **FALLBACK (저렴한 모델 전환)**만 지원했습니다.

CodeMate의 **RPM Throttling**을 통합하여 세 번째 옵션 추가:

**RPM_THROTTLE**: 한도 초과 시 분당 N회만 허용 (완전 차단 X)

### 모드 비교

| 모드 | 한도 초과 시 동작 | 장점 | 단점 |
|------|-----------------|------|------|
| **BLOCK** | 즉시 429 반환 | 비용 통제 확실 | 업무 중단 |
| **FALLBACK** | 저렴한 모델 전환 | 업무 연속성 + 비용 절감 | 성능 저하 |
| **RPM_THROTTLE** | 분당 N회만 허용 | 업무 연속성 | 비용 완전 통제 불가 |

### 설정 방법

**1. PostgreSQL 정책 테이블:**

```sql
-- usage_policies 테이블에 mode 컬럼 추가
ALTER TABLE usage_policies ADD COLUMN mode VARCHAR(20) DEFAULT 'BLOCK';
ALTER TABLE usage_policies ADD COLUMN rpm_limit INT DEFAULT 12;

-- 사용자별 정책 설정
UPDATE usage_policies SET
  daily_token_limit = 6000000,
  mode = 'RPM_THROTTLE',
  rpm_limit = 12
WHERE id = 1;
```

**2. 환경변수 (글로벌 활성화):**

```bash
export ENABLE_RPM_THROTTLING=true
export DEFAULT_RPM_LIMIT=12
```

**3. Redis 정책 (기존 CodeMate 방식):**

```bash
# Redis에서 정책 읽기 (CodeMate 호환)
redis-cli SET rate_limit:config '{"daily_token_bucket": 6000000, "rpm_limit": 12}'
```

### 동작 흐름

**RPM_THROTTLE 모드 활성화 시:**

```
사용자 요청
  ↓
1. 일일 사용량 확인: 7,000,000 / 6,000,000 (초과!)
  ↓
2. 모드 확인: RPM_THROTTLE
  ↓
3. 현재 분(HHMM) RPM 카운터 확인:
   redis.incr("rpm:{user_id}:202604061430")
   → 13 (13번째 요청)
  ↓
4. RPM 한도(12) 초과 → 429 반환
   "Daily token limit exceeded. Currently limited to 12 requests per minute."
  ↓
5. 다음 분(14:31)에는 다시 12회 허용
```

### 코드 예시

**custom_callback_v2_enhanced.py:**

```python
# 정책 조회
policy = await self._get_user_policy(user_id)
# → {"daily_limit": 6000000, "mode": "RPM_THROTTLE", "rpm_limit": 12}

# 한도 초과 확인
if current_usage >= policy["daily_limit"]:
    if policy["mode"] == "RPM_THROTTLE":
        # RPM 카운터 확인
        current_minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
        rpm_key = f"rpm:{user_id}:{current_minute}"
        rpm_count = await redis.incr(rpm_key)

        if rpm_count == 1:
            await redis.expire(rpm_key, 60)  # 60초 후 자동 삭제

        if rpm_count > policy["rpm_limit"]:
            raise HTTPException(status_code=429, detail="RPM limit exceeded")
```

---

## API Discovery (api.json)

### 개념

opencode, Continue 등 AI 코딩 CLI 도구들은 **api.json** 파일을 읽어 사용 가능한 모델 리스트를 발견합니다.

CodeMate에서 사용하는 형식을 통합했습니다.

### 파일 구조

**api.json:**

```json
{
  "enterprise_llm_gateway": {
    "id": "enterprise_llm_gateway",
    "name": "Enterprise LLM Gateway",
    "api": "https://api.company.com/v1",
    "models": {
      "claude-3-5-sonnet-20241022": {
        "name": "Claude 3.5 Sonnet",
        "provider": "anthropic",
        "maxInputTokens": 200000,
        "pricing": {"input": 0.003, "output": 0.015}
      },
      "claude-3-haiku-20240307": {
        "name": "Claude 3 Haiku",
        "tags": ["fast", "cost-effective", "fallback"]
      }
    },
    "fallback_models": {
      "primary_fallback": "claude-3-haiku-20240307"
    }
  }
}
```

### 서빙 방법

**1. LiteLLM에서 직접 서빙:**

```yaml
# config.yaml에서 참조
litellm_settings:
  api_json_path: /app/api.json
```

LiteLLM이 `/public/api.json` 엔드포인트로 자동 서빙합니다.

**2. nginx로 서빙 (CodeMate 방식):**

```nginx
location /api.json {
    alias /app/api.json;
    default_type application/json;
}
```

**3. Auth Service에서 서빙:**

```python
@app.get("/api.json")
async def get_api_json():
    with open("api.json") as f:
        return json.load(f)
```

### CLI 클라이언트 연동

**opencode CLI:**

```bash
# 환경변수 설정
export OPENCODE_AUTH_URL=https://auth.company.com
export OPENCODE_MODELS_URL=https://api.company.com

# 실행
opencode
# → 브라우저 열림 → SSO 로그인 → API 키 자동 획득
# → api.json에서 모델 리스트 로드
# → TUI에서 모델 선택 가능
```

**Continue (VSCode Extension):**

```json
// .continue/config.json
{
  "models": [],
  "customProviders": [
    {
      "provider": "openai-compatible",
      "apiBase": "https://api.company.com/v1",
      "apiKey": "sk-...",
      "modelsURL": "https://api.company.com/api.json"
    }
  ]
}
```

---

## K8s 배포

### 전체 스택 배포

**1. Namespace 생성:**

```bash
kubectl apply -f k8s/namespace.yaml
```

**2. Secrets 생성:**

```bash
# secrets-example.yaml을 복사 후 실제 값 입력
cp k8s/secrets-example.yaml k8s/secrets.yaml
vim k8s/secrets.yaml  # 값 변경

kubectl apply -f k8s/secrets.yaml
```

**3. 데이터베이스 배포:**

```bash
kubectl apply -f k8s/postgresql.yaml
kubectl apply -f k8s/redis.yaml

# Ready 대기
kubectl wait --for=condition=ready pod -l app=postgres -n llm-gateway --timeout=60s
kubectl wait --for=condition=ready pod -l app=redis -n llm-gateway --timeout=60s
```

**4. LiteLLM 배포:**

```bash
kubectl apply -f k8s/litellm.yaml

# Ready 대기
kubectl wait --for=condition=ready pod -l app=litellm -n llm-gateway --timeout=120s
```

**5. Auth Service 배포:**

```bash
kubectl apply -f k8s/auth-service.yaml

# Ready 대기
kubectl wait --for=condition=ready pod -l app=auth-service -n llm-gateway --timeout=120s
```

**6. Ingress 배포:**

```bash
kubectl apply -f k8s/ingress.yaml
```

**7. Warmup CronJob 배포:**

```bash
kubectl apply -f k8s/warmup-cronjob.yaml
```

### 확인

```bash
# 모든 리소스 확인
kubectl get all -n llm-gateway

# 헬스 체크
curl https://auth.company.com/health
curl https://api.company.com/health/liveliness

# 로그 확인
kubectl logs -f deploy/litellm -n llm-gateway
kubectl logs -f deploy/auth-service -n llm-gateway
```

### 스케일링

```bash
# LiteLLM 레플리카 증가 (800+ TPS 대응)
kubectl scale deployment litellm -n llm-gateway --replicas=5

# Auth Service 증가
kubectl scale deployment auth-service -n llm-gateway --replicas=3
```

---

## 사용 가이드

### 시나리오 1: 신규 사용자 온보딩

**1. SSO 로그인:**

사용자가 https://auth.company.com 접속 → SSO 인증 → 자동으로 사용자 계정 생성

**2. API 키 발급:**

대시보드에서 "Create New Key" → 별칭 입력 → `sk-...` 키 복사

**3. CLI 설정:**

```bash
export OPENCODE_MODELS_URL=https://api.company.com
# CLI가 OAuth flow로 자동 인증
```

### 시나리오 2: 관리자가 정책 변경

**1. Admin 로그인:**

proxy_admin 역할 사용자 로그인 → Admin Panel 접근

**2. 정책 변경:**

Daily Token Bucket: 8,000,000
RPM Limit: 15
→ "Apply Now" (즉시 적용) 또는 "Schedule for Midnight" (예약)

**3. 확인:**

```bash
# Redis 확인
kubectl exec deploy/redis -n llm-gateway -- redis-cli GET rate_limit:config
# → {"daily_token_bucket":8000000,"rpm_limit":15}
```

### 시나리오 3: 한도 초과 사용자 처리

**모드별 동작:**

```python
# BLOCK 모드
→ 즉시 429 반환
→ 사용자: "한도 초과, 내일 다시 시도"

# FALLBACK 모드
→ Haiku로 자동 전환
→ 사용자: 계속 사용 가능 (성능 저하)

# RPM_THROTTLE 모드
→ 분당 12회만 허용
→ 사용자: 천천히 사용 가능 (업무 연속성)
```

---

## 마이그레이션 가이드

### 기존 V2 사용자

**추가 작업:**

1. **Auth Service 배포**
   ```bash
   kubectl apply -f k8s/auth-service.yaml
   ```

2. **Callback 교체**
   ```bash
   # custom_callback_v2.py → custom_callback_v2_enhanced.py
   ```

3. **api.json 추가**
   ```bash
   # LiteLLM ConfigMap에 api.json 추가
   ```

**장점:**
- SSO 연동 → 사용자 편의성 ↑
- RPM Throttling → 업무 연속성 ↑
- Admin UI → 정책 관리 편의성 ↑

### 기존 CodeMate 사용자

**추가 작업:**

1. **V2 Callback 통합**
   ```bash
   # rate_limit.py → custom_callback_v2_enhanced.py
   ```

2. **Warmup Cron 추가**
   ```bash
   kubectl apply -f k8s/warmup-cronjob.yaml
   ```

3. **Hierarchical Policy 활성화 (선택)**
   ```sql
   -- team_policies 테이블 생성
   -- usage_policies에 team_id 추가
   ```

**장점:**
- Cold Start 최적화 → DB 부하 ↓
- Staggered Expiration → 자정 Thundering Herd 방지
- Stdout 로깅 → 대규모 확장성 ↑

---

## 결론

### 통합된 시스템의 강점

✅ **사용자 경험** (CodeMate 기여)
- SSO 로그인 + 웹 UI
- RPM Throttling (업무 연속성)
- API Discovery (CLI 연동)

✅ **대규모 성능** (V2 기여)
- Cold Start 최적화
- Staggered Expiration
- Warmup Cron
- Stdout → Vector → Kafka

✅ **유연성** (통합 시너지)
- 3가지 Rate Limit 모드 (BLOCK/FALLBACK/RPM_THROTTLE)
- Hierarchical Policy
- K8s 배포 완비

### 권장 설정

**중소 규모 (~500명):**
- Mode: RPM_THROTTLE (업무 연속성)
- Warmup: 선택 (Cold Start 적음)
- Logging: PostgreSQL 직접

**대규모 (6000-8000명, 800+ TPS):**
- Mode: FALLBACK (비용 + 연속성)
- Warmup: 필수 (23:50 매일)
- Logging: Vector → Kafka → ClickHouse

**최대 성능 (10,000+ 명):**
- Mode: BLOCK (비용 통제)
- Warmup: 필수 + 스케줄 최적화
- Logging: Kafka + ClickHouse
- LiteLLM Replicas: 10+
