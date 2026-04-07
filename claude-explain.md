# Claude Code - LLM Gateway 프로젝트 설명

> 세션 재시작 시 빠른 컨텍스트 파악을 위한 문서

**마지막 업데이트**: 2026-04-07
**프로젝트 상태**: ✅ 테스트 인프라 완성 (68개 테스트 100% 통과)

---

## 🎯 프로젝트 개요

### 이게 뭔가요?

**LLM Gateway** = Claude API에 대한 엔터프라이즈급 게이트웨이

**핵심 기능**:
- 🔐 SSO 기반 인증 (JWT RS256)
- 🚦 Rate Limiting (일일 토큰 제한, RPM 스로틀링)
- 👥 팀 기반 정책 관리
- 💰 비용 추적 및 사용량 모니터링
- 📊 Elasticsearch/ClickHouse 로깅

**스택**:
- Backend: FastAPI (Auth Service) + LiteLLM (Proxy)
- Database: PostgreSQL (메타데이터) + Redis (캐싱, Rate limiting)
- Logging: Kafka → Vector → Elasticsearch/ClickHouse
- Deployment: Docker Compose, Kubernetes

---

## 📂 프로젝트 구조

```
llm-gateway/
├── auth_service/              # SSO + JWT 인증 서비스
│   ├── main.py               # FastAPI 앱
│   ├── routes/               # API 엔드포인트
│   └── utils/                # JWT, DB 유틸리티
│
├── custom_callback.py        # Rate limiting 핵심 로직 ⭐
├── litellm_jwt_auth.py       # LiteLLM JWT 인증
├── redis_manager.py          # Redis 연결 관리
├── database.py               # PostgreSQL 연결
│
├── config.yaml               # LiteLLM 설정
├── init_db.sql               # DB 스키마
├── docker-compose.yml        # 프로덕션 환경
│
├── tests/                    # ✅ 완전한 테스트 스위트
│   ├── unit/                 # 51 tests (0.18s)
│   ├── integration/          # 17 tests (6.8s)
│   ├── TEST_GUIDE.md         # 📖 완전한 사용 가이드
│   └── docker-compose.test.yml
│
├── docs/                     # 상세 문서
├── k8s/                      # Kubernetes 매니페스트
└── tools/                    # 유틸리티 스크립트
```

---

## 🔑 핵심 파일 설명

### 1. `custom_callback.py` ⭐ 가장 중요!

**역할**: LiteLLM 요청마다 실행되는 Rate limiting 콜백

**핵심 로직**:
```python
class EnterpriseTokenLoggerEnhanced:
    async def async_pre_call_hook():
        # 1. JWT에서 user_id 추출
        # 2. Redis에서 정책 조회 (cache)
        # 3. 일일 토큰 사용량 체크
        # 4. RPM 제한 체크
        # 5. 제한 초과 시:
        #    - BLOCK: 429 에러
        #    - FALLBACK: Haiku로 전환
        #    - RPM_THROTTLE: 대기

    async def async_log_success_event():
        # 사용량 Redis에 기록
        # Kafka로 로그 전송
```

**정책 계층**: agent > team > user > default

---

### 2. `auth_service/main.py`

**역할**: SSO 로그인 + JWT 발급

**플로우**:
1. `/auth/sso/login` → SSO 리디렉트
2. `/auth/sso/callback` → SSO 토큰 교환
3. 사용자 자동 프로비저닝 (PostgreSQL)
4. JWT 발급 (RS256, 24시간)
5. 브라우저 쿠키 저장

**중요 엔드포인트**:
- `/.well-known/jwks.json` → LiteLLM이 JWT 검증에 사용

---

### 3. `init_db.sql`

**PostgreSQL 스키마**:
```sql
users (
  id UUID PRIMARY KEY,
  email VARCHAR,
  role VARCHAR CHECK (role IN ('user', 'team_admin', 'sys_admin')),
  team_id UUID → teams(id),
  api_key_hash VARCHAR UNIQUE NOT NULL
)

teams (
  id UUID PRIMARY KEY,
  team_name VARCHAR UNIQUE,
  policy_id INT → usage_policies(id)
)

usage_policies (
  id SERIAL PRIMARY KEY,
  daily_token_limit BIGINT,
  rate_limit_mode VARCHAR  -- BLOCK, FALLBACK, RPM_THROTTLE
)

agents (
  id UUID PRIMARY KEY,
  agent_name VARCHAR,
  policy_id INT
)

token_usage_logs (
  사용량 로그 (Kafka로도 전송)
)
```

---

### 4. `redis_manager.py`

**Redis 키 포맷**:
```
usage:daily:{user_id}:{YYYYMMDD}        → 일일 토큰 사용량
rpm:{user_id}:{YYYYMMDDHHMM}            → 분당 요청 수
policy:user:{user_id}                   → 정책 캐시 (5분 TTL)
policy:team:{team_id}
policy:agent:{agent_id}
```

**Staggered TTL**: 모든 키가 동시에 만료되지 않도록 user_id 해시 기반 오프셋 추가

---

## 🧪 테스트 현황 (완성!) ✅

### 전체 테스트: 68개 (100% 통과)

| 테스트 | 개수 | 시간 | 상태 |
|--------|------|------|------|
| **Unit Tests** | 51 | 0.18초 | ✅ 100% |
| **Integration Tests** | 17 | 6.8초 | ✅ 100% |

### 빠른 실행 방법

```bash
# Unit tests (가장 빠름, 의존성 없음)
pytest tests/unit/ -v

# Integration tests (Docker 필요)
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
pytest tests/integration/test_database_integration.py -v
# 자동으로 cleanup됨
```

### 테스트 커버리지

**Unit Tests (51개)**:
- ✅ JWT, SSO, RBAC, API Keys (13 tests)
- ✅ Rate Limiting 로직 (12 tests)
- ✅ Redis 키 포맷, TTL, 비용 계산 (11 tests)
- ✅ Pytest 프레임워크 (15 tests)

**Integration Tests (17개)**:
- ✅ PostgreSQL CRUD (6 tests)
- ✅ Redis 캐싱, Rate limiting (11 tests)

### 테스트 문서 위치

- **`tests/TEST_GUIDE.md`** ← 완전한 가이드 (필독!)
- `tests/README.md` ← 빠른 참조
- `tests/UNIT_TEST_SUMMARY.md` ← 상세 커버리지
- `tests/INTEGRATION_TEST_STRATEGY.md` ← 전략

---

## 🚀 로컬 실행 방법

### 1. 환경 설정

```bash
# .env 파일 생성
cp .env.example .env

# 필수 환경 변수
ANTHROPIC_API_KEY=sk-ant-...
POSTGRES_PASSWORD=your-password
LITELLM_MASTER_KEY=sk-1234
SESSION_SECRET=change-me
```

### 2. Docker로 전체 스택 실행

```bash
# 모든 서비스 시작
docker-compose up -d

# 서비스 확인
docker-compose ps

# 로그 확인
docker-compose logs -f auth-service
docker-compose logs -f litellm
```

### 3. 접속

- Auth Service: http://localhost:8000
- LiteLLM Proxy: http://localhost:4000
- PostgreSQL: localhost:5432
- Redis: localhost:6379

### 4. SSO 로그인 테스트

```bash
# 브라우저에서
http://localhost:8000/auth/sso/login

# Mock SSO 모드 (기본값)
# 실제 SSO 없이 테스트 가능
```

---

## 📊 Rate Limiting 작동 방식

### 시나리오: 사용자가 API 호출

1. **요청**: `POST /chat/completions` (with JWT)

2. **LiteLLM이 custom_callback.py 호출**:
   ```python
   async_pre_call_hook()
   ```

3. **정책 조회**:
   - Redis 캐시 확인: `policy:user:{user_id}`
   - 없으면 PostgreSQL 조회 (agent → team → user → default)
   - Redis에 5분간 캐싱

4. **사용량 체크**:
   ```python
   # 일일 토큰 제한
   current = redis.get(f"usage:daily:{user_id}:{today}")
   if current + request_tokens > daily_limit:
       if mode == "BLOCK": raise 429
       if mode == "FALLBACK": switch to Haiku

   # RPM 제한
   rpm_count = redis.get(f"rpm:{user_id}:{minute}")
   if rpm_count >= rpm_limit:
       if mode == "RPM_THROTTLE": await asyncio.sleep(...)
   ```

5. **요청 허용 or 거부**

6. **응답 후**:
   ```python
   async_log_success_event()
   # Redis 사용량 업데이트
   # Kafka로 로그 전송
   ```

---

## 🎨 아키텍처 다이어그램

```
사용자
  ↓
[브라우저]
  ↓ SSO 로그인
[Auth Service] → PostgreSQL (사용자 프로비저닝)
  ↓ JWT 발급
[LiteLLM Proxy]
  ↓ JWT 검증 (JWKS)
  ↓ Rate limiting (custom_callback.py)
  ├→ Redis (사용량, 정책 캐시)
  ├→ PostgreSQL (정책 조회)
  └→ Claude API
       ↓
  [응답]
       ↓
  [Kafka] → [Vector] → [Elasticsearch/ClickHouse]
```

---

## 🔧 주요 설정 파일

### `config.yaml` (LiteLLM)

```yaml
model_list:
  - model_name: claude-3-5-sonnet-20241022
    litellm_params:
      model: anthropic/claude-3-5-sonnet-20241022
      api_key: os.environ/ANTHROPIC_API_KEY

litellm_settings:
  callbacks: ["custom_callback.EnterpriseTokenLoggerEnhanced"]

  # JWT 인증
  auth_strategy: jwt
  jwt_public_key_url: http://auth-service:8000/.well-known/jwks.json
  jwt_audience: llm-gateway-api
```

### `docker-compose.yml` 주요 서비스

- `postgres`: 사용자, 팀, 정책 메타데이터
- `redis`: 캐싱, Rate limiting 카운터
- `auth-service`: SSO + JWT
- `litellm`: API 프록시 + Rate limiting
- `kafka`, `vector`, `elasticsearch`: 로깅 파이프라인

---

## 💡 중요 개념

### 1. Policy Hierarchy (정책 계층)

```
Agent Policy (최우선)
  ↓ (없으면)
Team Policy
  ↓ (없으면)
User Policy
  ↓ (없으면)
Default Policy
```

**예시**:
- Agent "customer-support"에 2M 토큰 할당
- 그 agent를 쓰는 모든 사용자는 2M 제한 적용
- Agent 정책이 없으면 User의 팀 정책 적용

### 2. Rate Limit Modes

- **BLOCK**: 제한 초과 시 429 에러
- **FALLBACK**: 제한 초과 시 Haiku로 자동 전환
- **RPM_THROTTLE**: RPM 제한 시 대기 후 재시도

### 3. Staggered TTL (Thundering Herd 방지)

```python
# 모든 키가 자정에 동시 만료되면 Redis 부하 급증
# 해결: user_id 해시 기반으로 0~3600초 오프셋 추가
hash_value = md5(user_id)[:8]
offset = int(hash_value, 16) % 3600
ttl = 86400 + offset  # 24h + 0~1h
```

---

## 📝 최근 작업 내역

### 세션 1: 테스트 인프라 구축 (2026-04-07)

1. ✅ **Unit Tests 작성** (51개)
   - Mock 기반, 의존성 없음
   - JWT, Rate limiting, RBAC 로직 검증
   - 0.18초 실행

2. ✅ **Integration Tests 작성** (17개)
   - Docker 기반 실제 PostgreSQL, Redis 연동
   - 자동 cleanup (docker-compose down)
   - 6.8초 실행

3. ✅ **테스트 문서화**
   - `tests/TEST_GUIDE.md`: 완전한 사용 가이드
   - `tests/README.md`: 빠른 참조
   - `tests/UNIT_TEST_SUMMARY.md`: 상세 커버리지
   - `tests/INTEGRATION_TEST_STRATEGY.md`: 전략

4. ✅ **Docker 환경 최적화**
   - `docker-compose.test.yml`: 테스트 전용 경량 환경
   - tmpfs 사용으로 빠른 시작
   - 별도 포트 (5433, 6380) 사용

---

## 🚧 다음 작업 (TODO)

### Priority 1 (중요)
- [ ] CI/CD 파이프라인 설정 (GitHub Actions)
- [ ] E2E 테스트 작성 (SSO → API → Logging 전체 플로우)
- [ ] 프로덕션 환경 배포 가이드

### Priority 2 (개선)
- [ ] Fallback 모니터링 + Slack 알림
- [ ] 월간 비용 리포트 자동화
- [ ] Time-based policy 스케줄 API

### Priority 3 (향후)
- [ ] ClickHouse 통합 (현재 주석 처리)
- [ ] 대시보드 구축
- [ ] 멀티 리전 지원

---

## 🔍 디버깅 팁

### Rate limiting이 작동하지 않는 경우

```bash
# 1. Redis 확인
docker exec -it llm-gateway-redis redis-cli
> KEYS usage:daily:*
> GET usage:daily:user-123:20260407

# 2. PostgreSQL 정책 확인
docker exec -it llm-gateway-postgres psql -U postgres -d llm_gateway
> SELECT * FROM usage_policies;
> SELECT * FROM users WHERE email = 'test@example.com';

# 3. LiteLLM 로그 확인
docker-compose logs -f litellm | grep "rate limit"

# 4. Custom callback 로그
docker-compose logs -f litellm | grep "EnterpriseTokenLogger"
```

### JWT 인증 실패

```bash
# JWKS 엔드포인트 확인
curl http://localhost:8000/.well-known/jwks.json

# LiteLLM 설정 확인
docker exec -it llm-gateway-litellm cat /app/config.yaml

# JWT 토큰 디코딩 (jwt.io 또는)
echo $TOKEN | base64 -d
```

---

## 📞 참고 문서

### 내부 문서
- `docs/DOCS.md` - 전체 문서 인덱스
- `docs/SSO_SERVICE.md` - SSO 통합 가이드
- `docs/TEAM_MANAGEMENT.md` - 팀 관리
- `docs/INTEGRATED_FEATURES.md` - 기능 상세
- `docs/ENTERPRISE_ARCHITECTURE.md` - 아키텍처 상세

### 외부 문서
- LiteLLM: https://docs.litellm.ai/
- Anthropic API: https://docs.anthropic.com/
- FastAPI: https://fastapi.tiangolo.com/

---

## 💭 세션 재시작 시 체크리스트

### 빠른 컨텍스트 파악 (5분)

1. ✅ 이 파일 읽기 (`claude-explain.md`)
2. ✅ `README.md` 훑어보기
3. ✅ 테스트 실행해보기
   ```bash
   pytest tests/unit/ -v
   ```

### 코딩 시작 전

1. 현재 작업 중인 기능 확인
   - TODO 섹션 참조
   - GitHub Issues/Projects 확인

2. 테스트 환경 확인
   ```bash
   docker-compose ps
   pytest tests/unit/ -v
   ```

3. 브랜치 확인
   ```bash
   git status
   git branch
   ```

### 막힐 때

1. **Rate limiting 관련**: `custom_callback.py` 확인
2. **인증 관련**: `auth_service/main.py`, `litellm_jwt_auth.py`
3. **DB 스키마**: `init_db.sql`
4. **테스트**: `tests/TEST_GUIDE.md`

---

**이 파일의 목적**: 세션이 중단되어도 5분 안에 프로젝트를 100% 이해하고 바로 작업 시작할 수 있도록!

**마지막 작업**: 테스트 인프라 완성 (68개 테스트 100% 통과) ✅
