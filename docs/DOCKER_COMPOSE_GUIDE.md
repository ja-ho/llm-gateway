# Docker Compose 사용 가이드

> Enterprise LLM Gateway 전체 스택 실행

---

## 📋 서비스 구성

| 서비스 | 포트 | 설명 |
|--------|------|------|
| **auth-service** | 8000 | SSO 인증 + 웹 UI + API 키 관리 |
| **litellm** | 4000 | LLM Proxy + Rate Limiting |
| **postgres** | 5432 | 데이터베이스 |
| **redis** | 6379 | 캐시 + 세션 + 토큰 카운터 |
| redis-commander | 8081 | Redis 웹 UI (선택) |
| pgadmin | 8080 | PostgreSQL 웹 UI (선택) |

---

## 🚀 빠른 시작

### 1. 환경 변수 설정

```bash
# .env 파일 생성
cp .env.example .env

# 필수 값 수정
vim .env
```

**최소 설정:**
```bash
# .env
LITELLM_MASTER_KEY=sk-your-master-key-change-me
ANTHROPIC_API_KEY=sk-ant-api03-XXXXXXXXXXXXX
OPENAI_API_KEY=sk-proj-XXXXXXXXXXXXX
SESSION_SECRET=$(openssl rand -hex 32)
```

### 2. 전체 스택 실행

```bash
# 빌드 + 실행
docker-compose up -d --build

# 로그 확인
docker-compose logs -f

# 상태 확인
docker-compose ps
```

### 3. 서비스 확인

**Auth Service (웹 UI):**
```
브라우저: http://localhost:8000
→ Mock SSO 자동 로그인 (개발 모드)
→ 대시보드 → API 키 발급
```

**LiteLLM API:**
```bash
curl http://localhost:4000/health/liveliness
```

**PostgreSQL (pgAdmin):**
```
브라우저: http://localhost:8080
Email: admin@example.com
Password: admin
```

**Redis (Redis Commander):**
```
브라우저: http://localhost:8081
```

---

## 📚 사용 시나리오

### 시나리오 1: 신규 사용자 온보딩

**1. 웹 로그인:**
```
http://localhost:8000
→ Mock SSO 자동 로그인 (mock.user)
→ 대시보드 접근
```

**2. API 키 발급:**
```
대시보드 → "Manage API Keys" → "Create Key"
→ 별칭 입력 (예: "my-first-key")
→ sk-... 키 복사
```

**3. API 호출:**
```bash
API_KEY="sk-..."  # 위에서 복사한 키

curl http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-3-5-sonnet-20241022",
    "messages": [{"role": "user", "content": "Hello"}],
    "max_tokens": 50
  }'
```

### 시나리오 2: Admin 권한으로 정책 변경

**1. Admin 권한 부여:**
```bash
# PostgreSQL에서 사용자 역할 변경
docker-compose exec postgres psql -U postgres -d llm_gateway

# SQL 실행
UPDATE "LiteLLM_UserTable"
SET user_role = 'proxy_admin'
WHERE user_id = 'mock.user';

\q
```

**2. 로그아웃 → 재로그인:**
```
http://localhost:8000/auth/logout
→ http://localhost:8000
→ 재로그인
```

**3. Admin Panel 접근:**
```
대시보드 → "Admin Panel" → "Manage Rate Limits"
→ Daily Token Bucket: 10000000 (1천만)
→ RPM Limit: 20
→ "Apply Now" 클릭
```

**4. 정책 확인:**
```bash
docker-compose exec redis redis-cli GET rate_limit:config
# → {"daily_token_bucket":10000000,"rpm_limit":20}
```

### 시나리오 3: RPM Throttling 테스트

**1. 낮은 한도 설정:**
```bash
# Admin Panel에서 설정
Daily Token Bucket: 100
RPM Limit: 3

# 또는 Redis에서 직접 설정
docker-compose exec redis redis-cli SET rate_limit:config '{"daily_token_bucket":100,"rpm_limit":3}'
```

**2. 사용량을 한도 초과로 설정:**
```bash
docker-compose exec redis redis-cli SET "bucket:mock.user:$(date +%Y-%m-%d)" 150 EX 86400
```

**3. API 호출 (3회 성공, 4회째 실패):**
```bash
for i in {1..5}; do
  echo "Request $i:"
  curl -s http://localhost:4000/v1/chat/completions \
    -H "Authorization: Bearer $API_KEY" \
    -H "Content-Type: application/json" \
    -d '{
      "model": "claude-3-5-sonnet-20241022",
      "messages": [{"role": "user", "content": "Hi"}],
      "max_tokens": 5
    }' | jq -r '.detail // "Success"'
  sleep 2
done
```

**예상 결과:**
```
Request 1: Success
Request 2: Success
Request 3: Success
Request 4: Daily token limit exceeded. Currently limited to 3 requests per minute.
Request 5: Daily token limit exceeded. Currently limited to 3 requests per minute.
```

---

## 🔧 개발 모드

### 코드 수정 시 재시작

**Auth Service 수정:**
```bash
# auth_service/ 코드 수정 후 (모듈화된 구조)
# auth_service/routers/*.py, auth_service/services/*.py 등
docker-compose restart auth-service

# 또는 재빌드
docker-compose up -d --build auth-service
```

**LiteLLM Callback 수정:**
```bash
# custom_callback_v2_enhanced.py 수정 후
docker-compose restart litellm
```

### 로그 실시간 확인

```bash
# 전체 로그
docker-compose logs -f

# 특정 서비스
docker-compose logs -f auth-service
docker-compose logs -f litellm

# 에러만
docker-compose logs -f | grep -i error
```

### 데이터베이스 접근

**PostgreSQL:**
```bash
# psql 접속
docker-compose exec postgres psql -U postgres -d llm_gateway

# 사용자 조회
SELECT user_id, user_email, user_role FROM "LiteLLM_UserTable";

# API 키 조회
SELECT user_id, key_alias, expires FROM "LiteLLM_VerificationToken";

# 사용량 조회
SELECT "user", "date", total_tokens, api_requests
FROM "LiteLLM_DailyUserSpend"
ORDER BY "date" DESC;
```

**Redis:**
```bash
# redis-cli 접속
docker-compose exec redis redis-cli

# 모든 키 확인
KEYS *

# 정책 확인
GET rate_limit:config

# 사용량 확인
GET "bucket:mock.user:2026-04-06"

# RPM 카운터 확인
KEYS rpm:*

# 세션 확인
KEYS session:*
```

---

## 🐛 문제 해결

### Auth Service 연결 실패

**증상:**
```
curl http://localhost:8000/health
# Connection refused
```

**해결:**
```bash
# 로그 확인
docker-compose logs auth-service

# 재시작
docker-compose restart auth-service

# 의존성 확인 (Redis, LiteLLM 실행 중이어야 함)
docker-compose ps
```

### LiteLLM 시작 실패

**증상:**
```
litellm container exits immediately
```

**해결:**
```bash
# 로그 확인
docker-compose logs litellm

# 주요 원인:
# 1. config.yaml 파일 없음 → 생성 필요
# 2. ANTHROPIC_API_KEY 없음 → .env에 설정
# 3. PostgreSQL 연결 실패 → postgres 상태 확인
```

### PostgreSQL 초기화 실패

**증상:**
```
init_db.sql not executed
```

**해결:**
```bash
# 볼륨 삭제 후 재시작
docker-compose down -v
docker-compose up -d

# 또는 수동 실행
docker-compose exec postgres psql -U postgres -d llm_gateway -f /docker-entrypoint-initdb.d/init_db.sql
```

### Redis 메모리 부족

**증상:**
```
OOM command not allowed when used memory > 'maxmemory'
```

**해결:**
```bash
# maxmemory 증가 (docker-compose.yml 수정)
command: redis-server --maxmemory 1gb --maxmemory-policy allkeys-lru

# 재시작
docker-compose restart redis
```

---

## 🧹 정리

### 특정 서비스만 중지

```bash
docker-compose stop auth-service
docker-compose stop litellm
```

### 전체 중지 (데이터 유지)

```bash
docker-compose down
```

### 전체 중지 + 데이터 삭제

```bash
docker-compose down -v
```

### 이미지 재빌드

```bash
# Auth Service 재빌드
docker-compose build --no-cache auth-service

# 전체 재빌드
docker-compose build --no-cache
```

---

## 🔐 프로덕션 배포

### .env 설정 체크리스트

```bash
# ✅ 필수: 강력한 비밀번호로 변경
POSTGRES_PASSWORD=<강력한 랜덤 비밀번호>
LITELLM_MASTER_KEY=sk-<강력한 랜덤 키>
SESSION_SECRET=<openssl rand -hex 32 출력값>

# ✅ 필수: 실제 SSO 설정
SSO_MOCK=false
SSO_AUTHORIZE_URL=https://sso.company.com/authorize
SSO_TOKEN_URL=https://sso.company.com/token
SSO_USERINFO_URL=https://sso.company.com/userinfo
SSO_ISSUER=https://sso.company.com
SSO_CLIENT_ID=<실제 클라이언트 ID>
SSO_CLIENT_SECRET=<실제 클라이언트 시크릿>

# ✅ 필수: 외부 URL 설정
AUTH_SERVICE_URL=https://auth.company.com
LITELLM_PUBLIC_URL=https://api.company.com

# ✅ 필수: 프로덕션 환경 표시
ENVIRONMENT=production
```

### docker-compose.prod.yml 사용

```bash
# 프로덕션용 compose 파일 사용
docker-compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

### 리소스 제한 추가

**docker-compose.prod.yml:**
```yaml
version: '3.8'

services:
  litellm:
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 2G
        reservations:
          cpus: '0.5'
          memory: 512M

  auth-service:
    deploy:
      resources:
        limits:
          cpus: '1'
          memory: 1G
        reservations:
          cpus: '0.25'
          memory: 256M
```

---

## 📊 모니터링

### 헬스 체크

```bash
# 전체 상태
docker-compose ps

# Auth Service
curl http://localhost:8000/health | jq

# LiteLLM
curl http://localhost:4000/health/liveliness | jq

# Redis
docker-compose exec redis redis-cli ping

# PostgreSQL
docker-compose exec postgres pg_isready -U postgres
```

### 리소스 사용량

```bash
docker stats
```

### 로그 수집

```bash
# 로그를 파일로 저장
docker-compose logs --since 1h > logs.txt

# 에러만 저장
docker-compose logs --since 1h | grep -i error > errors.txt
```

---

## 🎯 다음 단계

**로컬 테스트 완료 후:**

1. **K8s 배포**: `k8s/` 디렉토리의 YAML 파일 사용
2. **Vector 연동**: Stdout 로그를 Kafka로 전송
3. **Warmup Cron 설정**: 매일 23:50 실행
4. **부하 테스트**: locust 등으로 800+ TPS 검증

**문서 참고:**
- `INTEGRATED_FEATURES.md`: 통합 기능 가이드
- `COMPARISON_V2_vs_EXISTING.md`: V2 vs CodeMate 비교
- `ENTERPRISE_ARCHITECTURE.md`: V2 아키텍처 상세
