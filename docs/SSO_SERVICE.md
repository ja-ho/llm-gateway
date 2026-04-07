# SSO Service - Authentication & JWT Enrichment

## 개요

LLM Gateway의 SSO 서비스는 사용자 인증 및 Enriched JWT 발급을 담당합니다.
Proxy와 완전히 분리된 독립 서비스로, 인증과 권한 관리에만 집중합니다.

### 핵심 기능

1. **사용자 인증** - SSO 로그인 (내부 OIDC + 외부 SSO 연동)
2. **JWT 발급** - team_id, role, allowed_models 포함
3. **API Key 관리** - 가상 API Key 생성 및 관리
4. **사용자 프로비저닝** - 팀 자동 할당 및 역할 매핑
5. **JWKS 제공** - Proxy가 JWT 검증에 사용할 공개키 배포

---

## 아키텍처

###분리된 서비스 구조

```
┌─────────────────────────────────────────────────────┐
│                  SSO Service                         │
│  (auth_service - Port 8000)                         │
│                                                      │
│  1. 사용자 로그인 (OIDC/외부 SSO)                    │
│  2. DB 조회 → team_id, role 획득                     │
│  3. Enriched JWT 생성 (RS256 서명)                   │
│  4. Session 저장 + JWT 반환                          │
│  5. JWKS 엔드포인트 제공 (/.well-known/jwks.json)   │
└─────────────────────────────────────────────────────┘
           │
           │ (JWT 발급)
           ↓
┌─────────────────────────────────────────────────────┐
│                  LLM Proxy                          │
│  (litellm_proxy - Port 4000)                        │
│                                                      │
│  1. JWT 검증 (JWKS에서 공개키 가져옴)                 │
│  2. Payload에서 team_id, role 추출                   │
│  3. Redis에서 team policy 조회 (DB X)                │
│  4. Rate limiting & Permission check                 │
│  5. LLM API 호출                                     │
└─────────────────────────────────────────────────────┘
```

### 성능 최적화

**SSO 로그인 시 (1회)**
```
OIDC 인증 → DB 조회 (user + team) → JWT 생성 → Session 저장
```

**Proxy 요청 시 (매번)**
```
JWT 검증 (JWKS 캐시) → Payload 읽기 → Redis 조회 → Rate limiting
```

**DB 쿼리 비교:**
- Before: 매 요청마다 DB 쿼리 2-4개
- After: **JWT 사용 시 0개** (Redis만)

---

## JWT Payload 구조

### Enriched JWT Claims

```json
{
  // Standard JWT claims
  "iss": "llm-gateway-sso",
  "aud": "llm-gateway-proxy",
  "sub": "emp12345",
  "iat": 1234567890,
  "exp": 1234654290,
  "nbf": 1234567890,

  // User info
  "email": "john.doe@company.com",
  "name": "John Doe",

  // Enriched claims (LLM Gateway specific)
  "user_id": "emp12345",
  "team_id": "11111111-e89b-12d3-a456-426614174000",
  "team_name": "Engineering",
  "role": "team_admin",
  "allowed_models": []  // Optional: 비어있으면 팀 정책 따름
}
```

### Claim 설명

| Claim | 설명 | 사용처 |
|-------|------|--------|
| `sub` | User ID (employee ID) | 사용자 식별 |
| `email` | 이메일 | 로깅, 알림 |
| `name` | 표시 이름 | UI |
| **`team_id`** | 팀 UUID | **팀 정책 조회** |
| **`team_name`** | 팀 이름 | 로깅 |
| **`role`** | 역할 (user/team_admin/sys_admin) | **권한 체크** |
| `allowed_models` | 허용 모델 목록 (선택) | 모델 제한 |

---

## 설정 및 배포

### 1. JWT 키 생성

```bash
# RS256 키 페어 생성
./scripts/generate_jwt_keys.sh

# 생성된 파일:
# - keys/jwt-private.pem (비밀키 - SSO 서비스만 사용)
# - keys/jwt-public.pem  (공개키)
# - keys/jwks.json       (JWKS 포맷 - Proxy가 사용)
```

**보안 주의사항:**
- `jwt-private.pem`은 절대 version control에 커밋 금지
- Production: AWS Secrets Manager, HashiCorp Vault 등에 저장
- 90-180일마다 키 로테이션

### 2. 환경 변수 설정

**SSO Service (.env)**
```bash
# JWT 서명 키
JWT_PRIVATE_KEY_PATH=/secure/path/jwt-private.pem
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy

# JWKS 파일 경로
JWT_JWKS_FILE_PATH=keys/jwks.json

# Database (사용자 프로비저닝용)
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=llm_gateway
POSTGRES_USER=postgres
POSTGRES_PASSWORD=your-password

# Redis (세션 저장)
REDIS_URL=redis://localhost:6379/0

# 외부 SSO 연동 (Optional)
SSO_AUTHORIZE_URL=https://idp.company.com/oauth2/authorize
SSO_TOKEN_URL=https://idp.company.com/oauth2/token
SSO_USERINFO_URL=https://idp.company.com/oauth2/userinfo
SSO_CLIENT_ID=llm-gateway-prod
SSO_CLIENT_SECRET=your-secret
SSO_REDIRECT_URI=https://sso.company.com/auth/callback
```

**Proxy (.env)**
```bash
# JWT 검증 (SSO의 JWKS 엔드포인트)
JWT_JWKS_URL=https://sso.company.com/.well-known/jwks.json
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy

# Database (팀 정책 조회용 - fallback만)
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=llm_gateway
POSTGRES_USER=postgres
POSTGRES_PASSWORD=your-password

# Redis (정책 캐싱)
REDIS_URL=redis://localhost:6379/0
```

### 3. 서비스 시작

```bash
# SSO Service
cd auth_service
python app.py

# 또는 Docker
docker run -p 8000:8000 \
  -v /secure/keys:/app/keys \
  -e JWT_PRIVATE_KEY_PATH=/app/keys/jwt-private.pem \
  llm-gateway-sso

# LLM Proxy
litellm --config proxy_config.yaml --port 4000
```

---

## 사용 시나리오

### 시나리오 1: 내부 SSO (자체 JWT 발급)

**흐름:**
1. 사용자가 SSO 로그인 페이지 접속: `https://sso.company.com/auth/sso-redirect`
2. OIDC 인증 (자체 구현 또는 외부 IdP)
3. SSO 서비스가 DB 조회:
   - User 정보
   - Team 할당 (`team_id`, `team_name`)
   - Role (`user`, `team_admin`, `sys_admin`)
4. **Enriched JWT 생성** (RS256 서명, 24시간 유효)
5. Session 저장 + Cookie 설정
6. Dashboard 리다이렉트

**JWT 사용:**
```bash
# 사용자가 Dashboard에서 JWT 복사
curl http://sso.company.com/keys/jwt-token

# Response:
{
  "jwt": "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9...",
  "user_id": "emp12345",
  "team_name": "Engineering",
  "role": "team_admin"
}

# Proxy에 JWT로 요청
curl -X POST http://proxy.company.com/v1/chat/completions \
  -H "Authorization: Bearer eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9..." \
  -d '{"model": "claude-3-5-sonnet-20241022", ...}'
```

### 시나리오 2: 외부 SSO 연동 (JWT Enrichment)

**흐름:**
1. 사용자가 외부 SSO (Keycloak, Okta, Azure AD) 로그인
2. SSO Service가 OIDC callback 처리
3. 외부 ID Token 수신
4. SSO Service가 DB 조회하여 내부 정보 획득:
   - team_id (외부 SSO는 모름)
   - role (외부 SSO의 groups를 role로 매핑)
5. **JWT Re-signing** (외부 payload + 내부 enriched claims)
6. Session 저장 + 새 JWT 반환

**코드 예시:**
```python
# auth_service/routers/auth.py
# 외부 SSO callback에서:

id_token = tokens.get("id_token")
external_payload = jwt.decode(id_token, options={"verify_signature": False})

# DB에서 team_id 조회
db_user = await db_manager.get_user_policy(user_id)

# JWT enrichment
enriched_jwt = jwt_gen.enrich_external_jwt(
    external_payload=external_payload,
    team_id=str(db_user.get("team_id")),
    team_name=db_user.get("team_name"),
    role=db_user.get("role"),
    allowed_models=db_user.get("allowed_models")
)
```

### 시나리오 3: API Key 방식 (레거시)

**사용자가 API Key 선호하는 경우:**

1. Dashboard → API Keys → Generate API Key
2. `sk-xxx` 형식의 Virtual API Key 생성
3. DB에 해시 저장 (user_id와 연결)
4. Proxy는 API Key 인증:
   - Redis cache 조회
   - 없으면 DB 조회 (Cold Start)
   - user_id로 policy 조회 (기존 방식)

**성능:**
- JWT: DB 쿼리 0개 (Redis만)
- API Key: DB 쿼리 1-2개 (Cold Start시)

**권장:** JWT 사용 (더 빠르고 stateless)

---

## API 레퍼런스

### SSO Endpoints

#### GET /auth/sso-redirect
SSO 로그인 시작

**Response:** Redirect to OIDC authorize URL

#### GET /auth/callback
SSO callback (OIDC authorization code)

**Query Params:**
- `code`: Authorization code
- `state`: CSRF token

**Response:** Redirect to `/dashboard` with session cookie

#### GET /auth/logout
로그아웃 (세션 삭제)

**Response:** Redirect to `/`

### JWT & Keys Endpoints

#### GET /keys/jwt-token
현재 사용자의 JWT 조회

**Authentication:** Session cookie required

**Response:**
```json
{
  "jwt": "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9...",
  "user_id": "emp12345",
  "email": "john@company.com",
  "team_name": "Engineering",
  "role": "team_admin",
  "usage_example": "curl -H 'Authorization: Bearer eyJ...'"
}
```

#### GET /.well-known/jwks.json
JWKS 엔드포인트 (공개키 배포)

**Authentication:** None (public)

**Response:**
```json
{
  "keys": [
    {
      "kty": "RSA",
      "use": "sig",
      "kid": "llm-gateway-2024",
      "alg": "RS256",
      "n": "xGOr-H7A...",
      "e": "AQAB"
    }
  ]
}
```

**사용처:** Proxy가 JWT 검증 시 자동으로 호출

#### POST /keys/create
API Key 생성 (레거시)

**Form Data:**
- `alias`: Key 이름

**Response:** HTML page with generated API key

---

## 외부 SSO 통합 가이드

### 지원 SSO Providers

1. **Keycloak**
2. **Okta**
3. **Azure AD (Entra ID)**
4. **Google Workspace**
5. **Auth0**
6. **기타 OIDC 호환 IdP**

### Keycloak 연동 예시

**1. Keycloak에서 Client 생성**
- Client ID: `llm-gateway-prod`
- Client Protocol: `openid-connect`
- Access Type: `confidential`
- Valid Redirect URIs: `https://sso.company.com/auth/callback`
- Mappers 추가:
  - `team` mapper → `department` attribute
  - `roles` mapper → `groups` membership

**2. 환경 변수 설정**
```bash
SSO_AUTHORIZE_URL=https://keycloak.company.com/realms/company/protocol/openid-connect/auth
SSO_TOKEN_URL=https://keycloak.company.com/realms/company/protocol/openid-connect/token
SSO_USERINFO_URL=https://keycloak.company.com/realms/company/protocol/openid-connect/userinfo
SSO_CLIENT_ID=llm-gateway-prod
SSO_CLIENT_SECRET=your-secret-from-keycloak
SSO_REDIRECT_URI=https://sso.company.com/auth/callback
```

**3. 역할 매핑 설정**

Keycloak groups → LLM Gateway roles:
- `sys-admins` group → `sys_admin` role
- `team-leads` group → `team_admin` role
- (default) → `user` role

**코드:**
```python
# auth_service/services/sso.py
def extract_user_data(self, userinfo: Dict[str, Any]) -> Dict[str, Any]:
    roles = userinfo.get("groups", [])

    role = "user"  # default
    if "sys-admins" in roles:
        role = "sys_admin"
    elif "team-leads" in roles:
        role = "team_admin"

    return {
        "user_id": userinfo.get("preferred_username"),
        "email": userinfo.get("email"),
        "name": userinfo.get("name"),
        "team_name": userinfo.get("department"),
        "role": role
    }
```

### Azure AD 연동 예시

**App Registration 설정:**
- Redirect URI: `https://sso.company.com/auth/callback`
- Token configuration → Add optional claims:
  - `email`, `preferred_username`, `name`
  - `groups` (for role mapping)
- API permissions:
  - `User.Read`
  - `GroupMember.Read.All`

**환경 변수:**
```bash
SSO_AUTHORIZE_URL=https://login.microsoftonline.com/{tenant-id}/oauth2/v2.0/authorize
SSO_TOKEN_URL=https://login.microsoftonline.com/{tenant-id}/oauth2/v2.0/token
SSO_USERINFO_URL=https://graph.microsoft.com/v1.0/me
SSO_CLIENT_ID={application-id}
SSO_CLIENT_SECRET={client-secret}
SSO_REDIRECT_URI=https://sso.company.com/auth/callback
```

---

## 모니터링 및 운영

### Health Check

```bash
# SSO Service
curl http://sso.company.com/health
# Response: {"status": "healthy", "service": "llm-gateway-sso"}

# JWKS 엔드포인트
curl http://sso.company.com/.well-known/jwks.json
# Response: {"keys": [...]}
```

### 로그 모니터링

**중요 로그:**
```
Generated JWT for user=emp12345, team=Engineering (11111111-...), role=team_admin
JWT verified: user=emp12345, team=Engineering (11111111-...), role=team_admin
Enriched external JWT for user=emp12345, team=Engineering, role=team_admin
```

**에러 로그:**
```
JWT private key not loaded. Cannot sign tokens.
JWKS file not found at keys/jwks.json
User {user_id} provisioned and cached
```

### JWT 키 로테이션

**절차:**
1. 새 키 생성:
   ```bash
   ./scripts/generate_jwt_keys.sh keys-new
   ```

2. JWKS에 새 키 추가 (kid 변경):
   ```json
   {
     "keys": [
       {"kid": "llm-gateway-2024", ...},  // 기존 키
       {"kid": "llm-gateway-2025", ...}   // 새 키
     ]
   }
   ```

3. SSO Service 재시작 (새 private key 사용)

4. 24시간 대기 (기존 JWT 만료)

5. JWKS에서 구 키 제거

---

## 트러블슈팅

### Q1: "JWT private key not loaded" 오류

**원인:** 환경 변수 `JWT_PRIVATE_KEY_PATH`가 잘못됨

**해결:**
```bash
# 키 경로 확인
ls -la /secure/path/jwt-private.pem

# 권한 확인
chmod 600 /secure/path/jwt-private.pem

# 환경 변수 확인
echo $JWT_PRIVATE_KEY_PATH
```

### Q2: Proxy에서 "Invalid JWT token" 오류

**원인:** JWKS URL 불일치 또는 키 mismatch

**해결:**
```bash
# Proxy 환경 변수 확인
echo $JWT_JWKS_URL

# JWKS 엔드포인트 접근 가능한지 확인
curl https://sso.company.com/.well-known/jwks.json

# kid (Key ID) 일치 확인
jwt.io에서 JWT 디코딩 → header의 kid 확인
```

### Q3: team_id가 null로 나옴

**원인:** DB 프로비저닝 실패 또는 팀 없음

**해결:**
```sql
-- 사용자 팀 확인
SELECT id, username, team_id FROM users WHERE id = 'emp12345';

-- 팀 할당
UPDATE users SET team_id = '11111111-e89b-12d3-a456-426614174000'
WHERE id = 'emp12345';

-- 로그아웃 후 재로그인 (JWT 재발급)
```

### Q4: SSO 로그인 후 Dashboard에 JWT가 없음

**원인:** Session에 JWT 저장 안됨

**해결:**
```python
# auth_service/routers/auth.py 확인
user_data["jwt"] = enriched_jwt  # 이 줄 있는지 확인

# Redis session 확인
redis-cli
> GET session:{session_id}
> TTL session:{session_id}
```

---

## 보안 고려사항

### 1. JWT 키 관리

- ✅ Private key는 **절대** Git에 커밋 금지
- ✅ Production: Secret Manager 사용 (AWS Secrets Manager, Vault)
- ✅ 개발/스테이징/프로덕션 환경별 **다른 키** 사용
- ✅ 90-180일마다 키 로테이션

### 2. JWT Expiry

- 기본: 24시간 (조정 가능)
- Refresh token 미지원 (재로그인 필요)
- Session TTL과 동일하게 설정 권장

### 3. JWKS 엔드포인트

- ✅ Public 접근 허용 (인증 불필요)
- ✅ CORS 허용 (Proxy가 fetch)
- ✅ Rate limiting 적용 권장 (DDoS 방지)

### 4. HTTPS 필수

- SSO Service: HTTPS 필수
- Proxy: HTTPS 필수
- Cookie: `Secure` flag 설정

---

## 다음 단계

### 완료된 기능

- ✅ 내부 SSO (자체 JWT 발급)
- ✅ 외부 SSO 연동 (JWT enrichment)
- ✅ Team-based 프로비저닝
- ✅ Role mapping
- ✅ JWKS 엔드포인트

### 향후 개선 사항

1. **Refresh Token 지원**
   - 24시간 후 재로그인 불편 해소
   - Access token (1시간) + Refresh token (7일)

2. **Multi-tenancy**
   - Organization 단위 관리
   - Organization별 JWKS URL

3. **API Key 테이블 분리**
   - 현재: users 테이블에 통합
   - 개선: api_keys 테이블 (key_name, last_used, revoked_at)

4. **MFA (Multi-Factor Authentication)**
   - TOTP 지원
   - SMS/Email OTP

5. **Audit Logging**
   - 로그인 이력
   - JWT 발급 이력
   - 팀 변경 이력

---

## 참고 자료

- [TEAM_MANAGEMENT.md](./TEAM_MANAGEMENT.md) - 팀 관리 기능
- [USE_CASE_VALIDATION.md](./USE_CASE_VALIDATION.md) - 유즈케이스
- JWT.io - https://jwt.io (JWT 디버깅)
- JWKS Spec - RFC 7517
- OIDC Spec - https://openid.net/specs/openid-connect-core-1_0.html
