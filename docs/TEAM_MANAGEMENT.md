# Team Management - 팀 기반 토큰 관리 및 권한 제어

## 개요

LLM Gateway의 팀 관리 기능은 조직 내 팀별로 토큰 사용량을 관리하고, 모델 및 API 접근 권한을 제어할 수 있는 기능입니다.

### 핵심 기능

1. **팀별 토큰 할당량 관리** - 팀 단위로 daily/monthly 토큰 제한
2. **팀별 모델 접근 제어** - 특정 모델만 사용하도록 제한 (예: Claude만, Llama만)
3. **팀별 API 라우트 제한** - 특정 API 엔드포인트만 허용 (예: chat만, embedding 제외)
4. **3-tier 역할 시스템** - user, team_admin, sys_admin
5. **SSO 자동 프로비저닝** - OIDC 클레임에서 팀/역할 자동 추출 및 할당

---

## 아키텍처

### 서비스 분리 구조

```
┌─────────────────────────────────────────────────────┐
│  SSO Service (auth_service - Port 8000)             │
│  - 사용자 로그인 (OIDC/외부 SSO)                     │
│  - DB 조회 → team_id, role 획득                      │
│  - Enriched JWT 생성 (team_id, role 포함)           │
│  - 팀 관리 Admin UI                                  │
└─────────────────────────────────────────────────────┘
           │
           │ JWT (team_id, role, allowed_models 포함)
           ↓
┌─────────────────────────────────────────────────────┐
│  LLM Proxy (litellm - Port 4000)                    │
│  - JWT 검증 (JWKS에서 공개키 가져옴)                 │
│  - Payload에서 team_id 직접 읽기 (DB 조회 X)        │
│  - Redis에서 team policy만 조회                     │
│  - Rate limiting & Permission check                  │
└─────────────────────────────────────────────────────┘
```

**성능 최적화:**
- JWT 인증 시: DB 쿼리 0개 (Redis만)
- API Key 인증 시: DB 쿼리 1-2개 (Cold Start)

### 정책 우선순위 (Policy Resolution)

```
Agent Policy (최우선)
    ↓ (없으면)
Team Policy
    ↓ (없으면)
User Policy
    ↓ (없으면)
Default (무제한)
```

**예시:**
- Engineering 팀: 5M tokens/day, 모든 모델 허용
- Data Science 팀: 8M tokens/day, Claude/Llama만 허용
- Customer Success 팀: 2M tokens/day, Haiku만 허용

### 데이터베이스 스키마

```sql
teams (
    id UUID PRIMARY KEY,
    team_name VARCHAR(100) UNIQUE,
    description TEXT,
    policy_id INT,                    -- 팀별 사용량 정책
    allowed_models JSONB,             -- 허용된 모델 목록 ([] = 전체 허용)
    allowed_routes JSONB,             -- 허용된 API 라우트 ([] = 전체 허용)
    is_active BOOLEAN
)

users (
    id UUID PRIMARY KEY,
    username VARCHAR(100),
    email VARCHAR(255),
    name VARCHAR(255),
    team_id UUID,                     -- 소속 팀
    role VARCHAR(20),                 -- user | team_admin | sys_admin
    agent_id UUID,
    policy_id INT,
    api_key_hash VARCHAR(255)
)
```

---

## 사용 예시

### 1. 팀 생성 (Web UI)

**Admin Panel → Manage Teams → Create New Team**

```
Team Name: Engineering
Description: Core engineering team
Usage Policy: engineering_team_policy (5M tokens/day)
Allowed Models: [] (전체 허용)
Allowed Routes: [] (전체 허용)
```

### 2. 팀 생성 (REST API)

```bash
curl -X POST http://localhost:8000/admin/teams \
  -H "Authorization: Bearer ${ADMIN_TOKEN}" \
  -d "team_name=Data Science" \
  -d "description=AI/ML team" \
  -d "policy_id=2" \
  -d 'allowed_models=["claude-3-5-sonnet-20241022", "llama-3-70b"]' \
  -d 'allowed_routes=["/v1/chat/completions", "/v1/embeddings"]'
```

### 3. 모델 접근 제한 예시

**시나리오:** Data Science 팀은 Claude와 Llama만 사용 가능

```json
{
  "team_name": "Data Science",
  "allowed_models": [
    "claude-3-5-sonnet-20241022",
    "claude-3-opus-20240229",
    "llama-3-70b",
    "llama-3-8b"
  ]
}
```

**결과:**
- ✅ `POST /v1/chat/completions` with `model: claude-3-5-sonnet-20241022` → 허용
- ❌ `POST /v1/chat/completions` with `model: gpt-4` → **403 Forbidden**
  ```json
  {
    "detail": "Team 'Data Science' does not have access to model 'gpt-4'. Allowed models: claude-3-5-sonnet-20241022, llama-3-70b, ..."
  }
  ```

### 4. API 라우트 제한 예시

**시나리오:** Customer Success 팀은 chat completion만 허용, embedding 제외

```json
{
  "team_name": "Customer Success",
  "allowed_routes": ["/v1/chat/completions"]
}
```

**결과:**
- ✅ `POST /v1/chat/completions` → 허용
- ❌ `POST /v1/embeddings` → **403 Forbidden** (구현 예정)

---

## SSO 통합 및 JWT 인증

### 개요

팀 관리는 SSO 서비스와 긴밀하게 통합되어 있습니다:

1. **SSO 로그인** → OIDC 클레임에서 팀/역할 추출
2. **DB 프로비저닝** → 팀 자동 생성, 사용자 할당
3. **JWT 발급** → `team_id`, `role`, `allowed_models` 포함
4. **Proxy 검증** → JWT에서 team_id 읽어 정책 적용

### JWT Payload 예시

SSO 서비스가 발급하는 Enriched JWT:

```json
{
  "iss": "llm-gateway-sso",
  "aud": "llm-gateway-proxy",
  "sub": "emp12345",
  "email": "john.doe@company.com",
  "name": "John Doe",

  // Enriched claims (팀 관리 연동)
  "team_id": "11111111-e89b-12d3-a456-426614174000",
  "team_name": "Engineering",
  "role": "team_admin",
  "allowed_models": []  // 팀 정책 따름
}
```

### 자동 프로비저닝

SSO 로그인 시:
1. OIDC UserInfo에서 `department` → 팀 이름 추출
2. `roles` 클레임 → `user`/`team_admin`/`sys_admin` 매핑
3. DB에 팀이 없으면 자동 생성
4. 사용자에게 팀 할당 및 JWT 발급

**상세 가이드:** [SSO_SERVICE.md](./SSO_SERVICE.md) 참조

### 환경 변수 설정

**SSO Service (auth_service - Port 8000)**
```bash
# JWT 서명 키
JWT_PRIVATE_KEY_PATH=/secure/path/jwt-private.pem
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy

# 외부 SSO 연동 (Keycloak, Okta, Azure AD 등)
SSO_AUTHORIZE_URL=https://idp.company.com/oauth2/authorize
SSO_TOKEN_URL=https://idp.company.com/oauth2/token
SSO_USERINFO_URL=https://idp.company.com/oauth2/userinfo
SSO_CLIENT_ID=llm-gateway-prod
SSO_CLIENT_SECRET=your-secret-here
```

**LLM Proxy (litellm - Port 4000)**
```bash
# JWT 검증 (SSO의 JWKS 엔드포인트)
JWT_JWKS_URL=http://localhost:8000/.well-known/jwks.json
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy
```

---

## REST API 레퍼런스

### Teams API

#### GET /admin/teams
모든 팀 조회 (정책, 멤버 수 포함)

**Response:**
```json
{
  "teams": [
    {
      "team_id": "11111111-e89b-12d3-a456-426614174000",
      "team_name": "Engineering",
      "description": "Core engineering team",
      "policy_name": "engineering_team_policy",
      "daily_token_limit": 5000000,
      "member_count": 12,
      "allowed_models": [],
      "allowed_routes": [],
      "is_active": true
    }
  ]
}
```

#### POST /admin/teams
새 팀 생성

**Form Data:**
```
team_name: string (required)
description: string
policy_id: int (optional)
allowed_models: string (JSON array, default: "[]")
allowed_routes: string (JSON array, default: "[]")
```

**Example:**
```bash
curl -X POST http://localhost:8000/admin/teams \
  -d "team_name=Marketing" \
  -d "description=Marketing team" \
  -d "policy_id=3" \
  -d 'allowed_models=["claude-3-5-haiku-20241022"]'
```

#### PUT /admin/teams/{team_id}
팀 정보 수정

**Form Data:**
```
description: string (optional)
policy_id: int (optional)
allowed_models: string (JSON array, optional)
allowed_routes: string (JSON array, optional)
```

#### DELETE /admin/teams/{team_id}
팀 삭제 (팀원들의 team_id는 NULL로 변경됨)

#### GET /admin/teams/{team_id}/members
팀 멤버 조회

**Response:**
```json
{
  "members": [
    {
      "user_id": "emp12345",
      "username": "emp12345",
      "email": "john@company.com",
      "name": "John Doe",
      "role": "team_admin",
      "is_active": true,
      "created_at": "2024-01-15T09:00:00Z"
    }
  ]
}
```

#### POST /admin/teams/{team_id}/members
팀에 사용자 추가

**Form Data:**
```
user_id: string (required)
role: string (default: "user", options: user|team_admin|sys_admin)
```

#### DELETE /admin/teams/{team_id}/members/{user_id}
팀에서 사용자 제거

---

## 역할 기반 접근 제어 (RBAC)

### 역할 권한

| 역할 | 권한 |
|-----|------|
| **user** | - 자신의 API 키 관리<br>- 자신의 사용량 조회<br>- 소속 팀 정보 조회 |
| **team_admin** | - user 권한 전체<br>- 팀 멤버 관리 (예정)<br>- 팀 사용량 조회 (예정) |
| **sys_admin** | - 전체 시스템 관리<br>- 모든 팀/정책/에이전트 관리<br>- 전역 설정 변경 |

### 권한 체크 예시 (코드)

```python
from auth_service.dependencies import require_admin

@router.post("/admin/teams")
async def create_team(
    user: UserSession = Depends(require_admin),  # sys_admin만 허용
):
    # 팀 생성 로직
    pass
```

---

## 사용량 추적 및 분석

### 팀별 사용량 뷰

```sql
-- 팀별 일일 사용량
SELECT * FROM daily_usage_by_team
WHERE usage_date = CURRENT_DATE
ORDER BY total_tokens DESC;
```

**결과:**
```
team_name       | usage_date | total_tokens | request_count | active_users
----------------|------------|--------------|---------------|-------------
Engineering     | 2024-01-15 | 3,245,123    | 1,234         | 8
Data Science    | 2024-01-15 | 2,891,456    | 876           | 5
Marketing       | 2024-01-15 | 456,789      | 234           | 3
```

### Kibana 대시보드 쿼리

**팀별 모델 사용 분포:**
```json
{
  "query": {
    "bool": {
      "filter": [
        { "range": { "timestamp": { "gte": "now-24h" } } }
      ]
    }
  },
  "aggs": {
    "by_team": {
      "terms": { "field": "metadata.team_name.keyword" },
      "aggs": {
        "by_model": {
          "terms": { "field": "model.keyword" }
        }
      }
    }
  }
}
```

---

## 마이그레이션 가이드

### 기존 시스템에서 팀 관리 도입

#### 1단계: 데이터베이스 마이그레이션

```bash
psql -h $POSTGRES_HOST -U postgres -d llm_gateway \
  -f migrations/002_add_team_roles_and_permissions.sql
```

**변경 사항:**
- `users` 테이블에 `role`, `email`, `name` 컬럼 추가
- `teams` 테이블에 `allowed_models`, `allowed_routes`, `description`, `is_active` 컬럼 추가
- 샘플 팀 3개 생성 (Engineering, Data Science, Customer Success)
- 뷰 3개 생성 (daily_usage_by_team, team_policies, user_roles_overview)

#### 2단계: 기존 사용자 팀 할당

```sql
-- 예시: 모든 기존 사용자를 "Engineering" 팀에 할당
UPDATE users
SET team_id = (SELECT id FROM teams WHERE team_name = 'Engineering' LIMIT 1),
    role = 'user'
WHERE team_id IS NULL;
```

#### 3단계: SSO 연동 활성화

환경 변수 설정 후 재시작:
```bash
export JWT_JWKS_URL=https://your-idp.com/.well-known/jwks.json
export SSO_AUTHORIZE_URL=https://your-idp.com/oauth2/authorize
# ... 기타 SSO 설정
```

#### 4단계: 팀별 정책 설정

1. Admin Panel (`/admin/teams-ui`) 접속
2. 각 팀별로 적절한 정책 할당
3. 필요 시 모델/라우트 제한 설정

---

## 실전 시나리오

### 시나리오 1: 비용 관리 - 팀별 예산 할당

**배경:** 월 LLM 예산 $10,000을 팀별로 배분

**설정:**
```python
# Engineering: 50% 예산 ($5,000/month = ~150M tokens)
engineering_policy = {
    "daily_token_limit": 5_000_000,
    "monthly_token_limit": 150_000_000,
    "over_limit_action": "FALLBACK",
    "fallback_model": "claude-3-5-haiku-20241022"
}

# Data Science: 30% 예산 ($3,000/month = ~90M tokens)
ds_policy = {
    "daily_token_limit": 3_000_000,
    "monthly_token_limit": 90_000_000,
    "over_limit_action": "FALLBACK",
    "fallback_model": "llama-3-8b"
}

# Marketing: 20% 예산 ($2,000/month = ~60M tokens)
marketing_policy = {
    "daily_token_limit": 2_000_000,
    "monthly_token_limit": 60_000_000,
    "over_limit_action": "BLOCK"  # 초과 시 차단
}
```

### 시나리오 2: 보안 - 민감한 모델 접근 제한

**배경:** Claude Opus는 Engineering 팀만 사용 가능

**설정:**
```sql
-- Engineering 팀: 모든 모델 허용
UPDATE teams
SET allowed_models = '[]'::jsonb
WHERE team_name = 'Engineering';

-- 나머지 팀: Opus 제외
UPDATE teams
SET allowed_models = '["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022", "llama-3-70b", "llama-3-8b"]'::jsonb
WHERE team_name IN ('Data Science', 'Marketing', 'Customer Success');
```

### 시나리오 3: 규정 준수 - 특정 팀은 외부 모델 사용 금지

**배경:** Legal 팀은 사내 vLLM 모델만 사용 (데이터 유출 방지)

**설정:**
```json
{
  "team_name": "Legal",
  "allowed_models": [
    "llama-3-70b-vllm",
    "llama-3-8b-vllm",
    "mistral-7b-vllm"
  ],
  "allowed_routes": ["/v1/chat/completions"]
}
```

---

## 모니터링 및 알림

### 팀 할당량 초과 모니터링

```sql
-- 일일 사용량 90% 초과한 팀 조회
SELECT
    t.team_name,
    SUM(l.total_tokens) as used_tokens,
    p.daily_token_limit,
    ROUND(100.0 * SUM(l.total_tokens) / p.daily_token_limit, 1) as usage_percent
FROM token_usage_logs l
JOIN users u ON l.user_id = u.id
JOIN teams t ON u.team_id = t.id
JOIN usage_policies p ON t.policy_id = p.id
WHERE DATE(l.created_at) = CURRENT_DATE
GROUP BY t.team_name, p.daily_token_limit
HAVING SUM(l.total_tokens) > p.daily_token_limit * 0.9
ORDER BY usage_percent DESC;
```

### Slack 알림 예시 (예정)

```python
# 팀 할당량 90% 도달 시 Slack 알림
if team_usage >= team_limit * 0.9:
    send_slack_alert(
        channel="#llm-gateway-alerts",
        message=f"⚠️ Team '{team_name}' has used {usage_percent}% of daily quota"
    )
```

---

## 트러블슈팅

### Q1: 사용자가 팀에 자동 할당되지 않아요

**확인 사항:**
1. OIDC UserInfo에 `team`, `department`, `teams` 클레임이 있는지 확인
2. SSO 로그 확인: `auth_service/routers/auth.py`의 로그
3. 수동 할당:
   ```sql
   UPDATE users SET team_id = (SELECT id FROM teams WHERE team_name = 'Engineering')
   WHERE email = 'user@company.com';
   ```

### Q2: 모델 접근이 제한되지 않아요

**확인 사항:**
1. `custom_callback_v2_enhanced.py`의 Step 3 로직 확인
2. 팀의 `allowed_models` 설정 확인:
   ```sql
   SELECT team_name, allowed_models FROM teams WHERE team_name = 'Your Team';
   ```
3. `[]` (빈 배열) = 모든 모델 허용

### Q3: 역할이 SSO에서 추출되지 않아요

**확인 사항:**
1. OIDC UserInfo의 `roles` 또는 `groups` 클레임 확인
2. `litellm_jwt_auth.py`의 역할 매핑 로직 확인
3. 로그에서 추출된 역할 확인: `JWT verified successfully... role=XXX`

---

## 다음 단계

### 구현 예정 기능

1. **Team Admin 권한 강화**
   - 팀 관리자가 자기 팀 멤버 관리 가능
   - 팀 사용량 대시보드 제공

2. **API Route 권한 검증**
   - 현재는 모델 권한만 검증
   - Route 권한 검증 로직 추가 필요

3. **팀별 Cost 추적**
   - 모델별 가격 정보 연동
   - 팀별 월간 비용 리포트

4. **Self-Service Team 생성**
   - Team Admin이 직접 팀 생성 가능
   - 승인 워크플로우 추가

---

## 참고 자료

- **[SSO_SERVICE.md](./SSO_SERVICE.md)** - SSO 서비스 및 JWT 인증 (필독)
- [USE_CASE_VALIDATION.md](./USE_CASE_VALIDATION.md) - 전체 유즈케이스
- [UC_AGENT_BASED_POLICIES.md](./UC_AGENT_BASED_POLICIES.md) - Agent 정책
- [NEXT_STEPS.md](./NEXT_STEPS.md) - 프로덕션 배포 가이드
- Migration: `migrations/002_add_team_roles_and_permissions.sql`
- Database Views: `init_db.sql` (lines 270-345)
