# 엔터프라이즈 LLM 게이트웨이

[![CI](https://github.com/hooni/llm-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/hooni/llm-gateway/actions/workflows/ci.yml)
[![CD](https://github.com/hooni/llm-gateway/actions/workflows/cd.yml/badge.svg)](https://github.com/hooni/llm-gateway/actions/workflows/cd.yml)
[![Security](https://github.com/hooni/llm-gateway/actions/workflows/security.yml/badge.svg)](https://github.com/hooni/llm-gateway/actions/workflows/security.yml)

**10,000명 동시 사용자 지원** - JWT + SSO 인증, 토큰 사용량 제어, RPM 스로틀링을 갖춘 프로덕션 환경용 LLM 게이트웨이입니다. Kafka + ClickHouse를 활용한 비동기 로깅 파이프라인을 지원합니다. 코딩 에이전트 클라이언트(Roo Code, Cline, Claude Code, Continue)에 최적화되어 있습니다.

## 🆕 최근 개선 사항 (2026-04)

### Phase 1: Custom Callback 보안 및 안정성 (commit db22305)
- ✅ **Thundering Herd 버그 수정** (P0): Burst 요청 시 레이트 리밋 우회 방지
- ✅ **클라이언트 세션 ID 지원**: 코딩 에이전트가 Context-aware 세션 제공 가능
- ✅ **Telemetry 수집**: LOC(Lines of Code) 추적으로 ROI 분석 가능
- ✅ **Load Balancer IP 추출**: ALB/ELB 환경에서 정확한 클라이언트 IP 로깅
- ✅ **Redis Bytes 디코딩 안정화**: 타입 안정성 개선

### Phase 2: Redis Manager 프로덕션 버그 (commit 5c2aed8)
- ✅ **Staggered Expiration TTL 보호**: increment_usage가 TTL 덮어쓰기 방지
- ✅ **함수 시그니처 정합성**: date_str 파라미터 추가로 호출 에러 방지
- ✅ **Lock Ownership 보안**: UUID 기반 Lua script로 잘못된 Lock 해제 방지

### Phase 3: Database Manager 데이터 무결성 (commit e4df9ea)
- ✅ **23:59:59 시간 경계 버그**: timedelta(days=1) 사용으로 마지막 1초 데이터 손실 방지
- ✅ **SSO Race Condition**: auto_provision_user 트랜잭션 래핑으로 중복 팀 생성 방지
- ✅ **Team 삭제 원자성**: delete_team 트랜잭션으로 orphan 사용자 방지

자세한 내용: [CHANGELOG_2026_04.md](docs/CHANGELOG_2026_04.md) | [인증 아키텍처](docs/AUTHENTICATION_ARCHITECTURE.md#최신-개선-사항-2026-04)

## 🚀 빠른 시작

### 📦 환경별 Docker Compose 선택

프로젝트는 3가지 Docker Compose 환경을 제공합니다:

| 파일 | 목적 | 서비스 수 | 메모리 | Auth | LiteLLM | 사용 시점 |
|------|------|-----------|--------|------|---------|-----------|
| **docker-compose.dev.yml** | 소규모 통합 테스트 | 10개 | ~4GB | **8001** | **4001** | ✅ **개발/기능 확인** (권장) |
| docker-compose.yml | 전체 프로덕션 구성 | 17개 | ~8GB | 8000 | 4000 | 프로덕션 배포, 성능 테스트 |
| docker-compose.test.yml | 최소 단위 테스트 | 2-4개 | ~512MB | 8002 | 4002 | CI/CD, 빠른 테스트 |

**권장: `docker-compose.dev.yml` 사용 ⭐**
- 전체 시스템 동작 확인 가능
- 리소스 최소화 (노트북에서도 실행 가능)
- 모든 핵심 기능 포함
- **포트 충돌 방지** (기존 서비스와 별도 포트 사용)

### 사전 요구사항

- Docker Desktop (Windows/Mac) 또는 Docker Engine (Linux)
  - 최소 메모리: 4GB (dev), 8GB (full)
- LLM 프로바이더 API 키 (Anthropic, OpenAI 등)

### 1. 클론 및 설정

```bash
git clone <your-repo>
cd llm-gateway

# 환경 변수 파일 복사 및 편집
# Development 환경 (docker-compose.dev.yml용)
cp .env.example .env.dev
# .env.dev 파일에 API 키 설정 (포트는 이미 8001, 4001로 설정됨)

# Production 환경 (docker-compose.yml용)
cp .env.example .env
# .env 파일에 API 키 설정 (포트는 8000, 4000 사용)
```

### 2. 개발 환경 시작 (권장)

```bash
# 핵심 서비스만 시작 (PostgreSQL, Redis, Kafka, ClickHouse, LiteLLM, Auth, Workers)
docker-compose -f docker-compose.dev.yml --env-file .env.dev up -d

# UI 도구 포함 시작 (Redis Commander, pgAdmin, Kafka UI)
docker-compose -f docker-compose.dev.yml --env-file .env.dev --profile ui up -d

# 로그 확인
docker-compose -f docker-compose.dev.yml logs -f

# 중지 및 데이터 보존
docker-compose -f docker-compose.dev.yml down

# 중지 및 데이터 삭제 (완전 초기화)
docker-compose -f docker-compose.dev.yml down -v
```

**개발 환경 서비스 (docker-compose.dev.yml) - 포트 충돌 방지:**
- **PostgreSQL** (5435) - 사용자, 정책, 결제 로그
- **Redis** (6380) - 세션, 캐시, 토큰 카운터
- **Kafka + Zookeeper** (9094/9095, 2181) - 비동기 로깅
- **ClickHouse** (8125 HTTP / 9002 Native) - 분석용 로그 저장
- **Auth Service** (8001) - SSO, JWT 인증
- **LiteLLM Proxy** (4001) - LLM 게이트웨이
- **PostgreSQL Worker** - Kafka → PostgreSQL 결제 로그
- **ClickHouse Worker** - Kafka → ClickHouse 분석 로그

**UI 도구 (--profile ui):**
- Redis Commander (8082) - Redis 관리
- pgAdmin (8083) - PostgreSQL 관리
- Kafka UI (8084) - Kafka 토픽/메시지 확인

### 2-1. 전체 프로덕션 환경 시작 (고급)

전체 시스템을 테스트하려면:

```bash
# 전체 서비스 시작 (Elasticsearch, Kibana, Vector 등 포함)
docker-compose up -d
```

**추가 서비스:**
- **Elasticsearch** (9200) + **Kibana** (5601) - 로그 검색/시각화
- **Vector** - 로그 수집 및 라우팅
- **Monitoring Worker** - Fallback 모니터, 월간 리포트

### 3. 서비스 접근

**핵심 서비스 (Development 환경 - docker-compose.dev.yml):**
- **Auth Service (웹 UI)**: http://localhost:8001
- **LiteLLM API**: http://localhost:4001

**핵심 서비스 (Production 환경 - docker-compose.yml):**
- **Auth Service (웹 UI)**: http://localhost:8000
- **LiteLLM API**: http://localhost:4000

**UI 도구 (Development, --profile ui 필요):**
- **Redis Commander**: http://localhost:8082
- **pgAdmin**: http://localhost:8083
  - 사용자: admin@dev.local
  - 비밀번호: dev_admin
- **Kafka UI**: http://localhost:8084

**서비스 상태 확인:**
```bash
# 모든 서비스 상태
docker-compose -f docker-compose.dev.yml ps

# 특정 서비스 로그
docker-compose -f docker-compose.dev.yml logs -f litellm
docker-compose -f docker-compose.dev.yml logs -f auth-service

# 헬스 체크 (Development 환경)
curl http://localhost:8001/health  # Auth Service
curl http://localhost:4001/health/liveliness  # LiteLLM

# 헬스 체크 (Production 환경)
curl http://localhost:8000/health  # Auth Service
curl http://localhost:4000/health/liveliness  # LiteLLM
```

### 4. API 키 생성

**Development 환경:**
1. http://localhost:8001 접속
2. "Login with SSO" 클릭 (mock 모드: 자동 로그인)
3. "Manage API Keys"로 이동
4. API 키 생성 및 복사

**Production 환경:**
1. http://localhost:8000 접속 (동일한 절차)

### 5. 게이트웨이 테스트

**Development 환경:**
```bash
curl -X POST http://localhost:4001/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-3-5-sonnet-20241022",
    "messages": [{"role": "user", "content": "안녕하세요!"}],
    "stream": true
  }'
```

## 📂 프로젝트 구조

```
llm-gateway/
├── README.md                          # 이 파일
│
├── docker-compose.dev.yml             # 🚀 소규모 개발/테스트 환경 (권장)
├── docker-compose.yml                 # 📦 전체 프로덕션 구성
├── docker-compose.test.yml            # 🧪 최소 단위 테스트용
│
├── config.yaml                        # LiteLLM 설정 (자동 생성됨 - 편집 금지!)
├── init_db.sql                        # 데이터베이스 스키마
├── requirements.txt                   # Python 의존성
│
├── config/                            # 🔧 모듈식 프로바이더 설정 시스템 ⭐
│   ├── providers/                     # 프로바이더별 모델 정의 (8개)
│   │   ├── anthropic.yaml             # Claude models (5 models)
│   │   ├── openai.yaml                # GPT models (7 models)
│   │   ├── deepseek.yaml              # DeepSeek models (2 models)
│   │   ├── zhipu.yaml                 # GLM models (5 models)
│   │   ├── google.yaml                # Gemini models (4 models)
│   │   ├── alibaba.yaml               # Qwen models (5 models)
│   │   ├── baidu.yaml                 # ERNIE models (4 models)
│   │   └── moonshot.yaml              # Kimi models (3 models)
│   ├── enabled.yaml                   # 활성화할 프로바이더 목록
│   ├── litellm_settings.yaml          # LiteLLM 공통 설정
│   ├── build_config.py                # config.yaml 생성 스크립트
│   ├── README.md                      # 설정 가이드
│   └── MIGRATION_PLAN.md              # DB 마이그레이션 계획
│
├── auth_service/                      # 🔐 모듈식 FastAPI 인증 서비스
│   ├── config.py                      # Pydantic 설정
│   ├── models/                        # 데이터 검증 모델
│   ├── services/                      # 비즈니스 로직
│   ├── routers/                       # HTTP 엔드포인트
│   ├── utils/                         # 공유 유틸리티
│   ├── dependencies.py                # FastAPI 의존성
│   ├── app.py                         # 메인 애플리케이션
│   ├── requirements.txt
│   └── Dockerfile
│
├── custom_callback.py                 # 🎯 RPM 스로틀링을 지원하는 LiteLLM 콜백
├── redis_manager.py                   # Redis 작업
├── database.py                        # PostgreSQL 작업
├── litellm_jwt_auth.py                # JWT 인증
├── api.json                           # CLI 도구용 모델 검색
├── vector.yaml                        # Vector 로깅 설정
│
├── docs/                              # 📚 문서
│   ├── DOCS.md                        # 문서 인덱스
│   ├── redis-cluster.md               # Redis Cluster 가이드 (10K+ 확장) ⭐
│   ├── SSO_SERVICE.md                 # SSO 통합 가이드 ⭐
│   ├── TEAM_MANAGEMENT.md             # 팀 기반 정책 ⭐
│   ├── USE_CASE_VALIDATION.md         # 사용 사례 검증
│   ├── NEXT_STEPS.md                  # 배포 체크리스트
│   ├── DOCKER_COMPOSE_GUIDE.md        # 로컬 개발 가이드
│   ├── INTEGRATED_FEATURES.md         # 기능 문서
│   ├── ENTERPRISE_ARCHITECTURE.md     # 상세 아키텍처
│   ├── PERFORMANCE.md                 # 성능 최적화
│   ├── SCALING.md                     # 확장 가이드
│   ├── SSO_CONFIGURATION.md           # SSO 설정 가이드
│   ├── UC_AGENT_BASED_POLICIES.md     # 에이전트 기반 정책
│   ├── LOG_STORAGE_COMPARISON.md      # 로그 저장소 비교
│   ├── RESOURCE_REQUIREMENTS.md       # 리소스 요구사항
│   └── ANALYTICS_QUERIES.md           # 분석 쿼리 예제
│
├── migrations/                        # 🔄 데이터베이스 마이그레이션
│   ├── README.md
│   ├── 001_init.sql
│   └── 002_add_team_roles_and_permissions.sql
│
├── scripts/                           # 🔧 배치 스크립트 및 빠른 가이드
│   ├── start.bat                      # 서비스 시작 (Windows)
│   ├── stop.bat                       # 서비스 중지 (Windows)
│   ├── test.bat                       # 테스트 실행 (Windows)
│   ├── setup.bat                      # 초기 설정 (Windows)
│   ├── reset_clickhouse_dev.*         # ClickHouse 개발 환경 초기화 ⭐
│   ├── verify_clickhouse_schema.*     # ClickHouse 스키마 검증 (group_id 확인) ⭐
│   ├── insert_clickhouse_test_data.*  # ClickHouse 테스트 데이터 삽입 ⭐
│   ├── README_CLICKHOUSE_DEV.md       # ClickHouse 개발 도구 가이드 ⭐
│   └── 실행방법.txt                   # 빠른 시작 가이드 (한글)
│
├── workers/                           # 🔄 Kafka Workers (비동기 데이터 처리) ⭐
│   ├── kafka_postgres_worker.py       # Billing worker (Kafka → PostgreSQL)
│   ├── kafka_clickhouse_worker.py     # Analytics worker (Kafka → ClickHouse)
│   ├── Dockerfile                     # Worker 컨테이너 이미지
│   ├── requirements.txt               # Worker 의존성
│   └── README.md                      # Worker 배포 가이드
│
├── tools/                             # 🛠️ 유틸리티 및 헬퍼 스크립트
│   ├── hash_api_key.py                # API 키 해시 생성
│   ├── warmup_cron.py                 # 워밍업 크론 작업 (K8s)
│   ├── batch_worker.py                # 결제용 Kafka 컨슈머 (레거시)
│   ├── test_gateway.py                # 레거시 게이트웨이 테스트
│   ├── test_local.py                  # 레거시 로컬 테스트
│   ├── fallback_monitor.py            # Fallback 모니터링 (P1)
│   ├── monthly_cost_report.py         # 월간 비용 리포트 (P1)
│   └── locustfile.py                  # 부하 테스트 (P2)
│
├── tests/                             # 🧪 포괄적인 테스트 스위트 (신규) ⭐
│   ├── conftest.py                    # Pytest fixtures 및 설정
│   ├── pytest.ini                     # Pytest 설정
│   ├── requirements.txt               # 테스트 의존성
│   ├── README.md                      # 테스트 가이드
│   ├── UNIT_TEST_SUMMARY.md           # 단위 테스트 커버리지 상세 (50 tests ✅)
│   │
│   ├── unit/                          # ✅ 단위 테스트 (빠름, mock 전용)
│   │   ├── test_auth_logic.py         # JWT, SSO, RBAC, API keys (13 tests)
│   │   ├── test_ratelimit_logic.py    # Token limits, RPM, policies (12 tests)
│   │   ├── test_real_code.py          # 프로덕션 알고리즘 추출 (10 tests)
│   │   ├── test_basic.py              # 프레임워크 검증 (15 tests)
│   │   ├── test_redis_cluster_unit.py # Redis Cluster 로직 (19 tests) ⭐
│   │   └── test_workers.py            # Kafka Workers (26 tests) ⭐
│   │
│   ├── integration/                   # ⏳ 통합 테스트 (실제 서비스 필요)
│   │   ├── test_auth_service.py       # Auth service 전체 통합
│   │   ├── test_custom_callback.py    # Custom callback 통합
│   │   ├── test_workers_integration.py # Kafka Workers 통합 ⭐
│   │   ├── test_database_integration.py # Database 연동
│   │   ├── test_fallback_monitor.py   # Fallback 알림 (P1)
│   │   ├── test_monthly_cost_report.py # 비용 리포트 (P1)
│   │   ├── test_schedule_api.py       # Time-based 정책 (P2)
│   │   └── test_fullstack_integration.py # Full stack 통합
│   │
│   └── e2e/                           # 🚧 E2E 테스트 (전체 플로우)
│       └── test_complete_flow.py      # SSO → API → Logging
│
└── k8s/                               # ☸️ Kubernetes 매니페스트
    ├── namespace.yaml
    ├── postgresql.yaml
    ├── redis.yaml
    ├── redis-cluster.yaml             # Redis Cluster (3 masters + 3 replicas) ⭐
    ├── deploy-redis-cluster.sh        # Redis Cluster 배포 스크립트 ⭐
    ├── kafka.yaml                     # Kafka Cluster (Strimzi)
    ├── workers-deployment.yaml        # Kafka Workers 배포
    ├── litellm.yaml
    ├── auth-service.yaml
    ├── ingress.yaml
    ├── secrets-example.yaml
    ├── workers-secrets.yaml.template
    ├── warmup-cronjob.yaml
    └── deploy.sh                      # K8s 배포 스크립트
```

## 🏗️ 아키텍처 개요

### 서비스 분리 (SSO + Proxy)

```
┌─────────────────────────────────────────────────────────────┐
│                   SSO 서비스 (포트 8000)                     │
│  auth_service - FastAPI 애플리케이션                        │
│                                                              │
│  🔐 인증 및 사용자 관리                                     │
│  ├─ SSO 로그인 (OIDC/외부 SSO)                             │
│  ├─ 사용자 프로비저닝 (DB: 팀 할당, 역할 매핑)              │
│  ├─ JWT 생성 (RS256, team_id + role 추가)                  │
│  ├─ JWKS 엔드포인트 (/.well-known/jwks.json)               │
│  ├─ 세션 관리 (Redis)                                       │
│  ├─ 관리자 패널 (팀/정책/에이전트 관리)                     │
│  └─ OAuth 2.0 Device Flow (CLI 도구용)                     │
└─────────────────────────────────────────────────────────────┘
         │
         │ 강화된 JWT (포함: user_id, team_id, role, allowed_models)
         │ 또는 API Key (하위 호환성)
         ▼
┌─────────────────────────────────────────────────────────────┐
│              LLM Proxy (포트 4000) - LiteLLM                │
│                                                              │
│  🚀 속도 제한 및 요청 라우팅                                │
│  ┌────────────────────────────────────────────────────┐    │
│  │ custom_callback.py                                 │    │
│  │  ├─ async_pre_call_hook (동기 제어 플레인)        │    │
│  │  │   ├─ JWT 검증 (SSO의 JWKS)                     │    │
│  │  │   ├─ JWT payload에서 team_id 추출              │    │
│  │  │   ├─ Redis: 팀 정책 조회 (DB ✗)                │    │
│  │  │   ├─ 권한 확인 (모델, 라우트)                  │    │
│  │  │   ├─ 속도 제한 (일일/월간 한도)                │    │
│  │  │   └─ RPM 스로틀링 (한도 초과 시)               │    │
│  │  └─ async_log_success_event (비동기 데이터 플레인)│    │
│  │      ├─ Redis 카운터 업데이트                      │    │
│  │      └─ JSON 로그 출력 (stdout → Vector)          │    │
│  └────────────────────────────────────────────────────┘    │
└──────────┬──────────────────┬─────────────────────────────┘
           │                  │
           │ 4. LLM API       │ 3. 로그 (stdout)
           ▼                  ▼
    ┌──────────┐      ┌──────────────┐
    │   LLM    │      │   Vector     │
    │프로바이더│      │  (사이드카)   │
    │ (Claude, │      └──────┬───────┘
    │  OpenAI) │             │ Kafka로 전달
    └──────────┘             ▼
                     ┌───────────────┐
                     │  Kafka        │ (메시지 큐)
                     └───┬───────┬───┘
                         │       │
          ┌──────────────┘       └──────────────┐
          ▼                                     ▼
    ┌──────────────┐                   ┌──────────────┐
    │ ClickHouse   │                   │ PostgreSQL   │
    │   (분석)     │                   │   (결제)     │
    └──────────────┘                   └──────────────┘
```

**성능:**
- JWT 인증: **DB 쿼리 = 0회** (Redis만 사용)
- API Key 인증: DB 쿼리 = 1-2회 (Cold Start 폴백)
- 총 오버헤드: **< 10ms**

## ✨ 주요 기능

### 1. 이중 인증 시스템

**JWT 인증 (무상태, 고성능)**
- **SSO 서비스** (포트 8000)가 로그인 처리 및 팀 정보가 추가된 JWT 생성
- **JWT 강화**: `team_id`, `team_name`, `role`, `allowed_models`를 로그인 시 포함
- **LLM Proxy** (포트 4000)는 JWKS를 통해 JWT 검증 (DB 조회 없음, < 1ms)
- **OAuth 2.0 Device Flow** - CLI 도구용 (Roo Code, Cline, Claude Code, Continue)
- **RS256 서명**: 보안을 위한 비대칭 키 (SSO에 개인키, Proxy에 공개키)
- 1시간 토큰 만료 및 자동 갱신

**API Key 인증 (하위 호환성)**
- 기존 통합을 위한 전통적인 API 키 인증
- Redis 캐시 + PostgreSQL 폴백
- JWT와 API Key 방식 모두 병렬 지원

**SSO 인증 서비스 (별도 서비스)**
- **외부 SSO 통합**: OIDC/SAML (Keycloak, Azure AD, Okta)
- **Mock 모드**: 로컬 개발용 자동 로그인
- **사용자 자동 프로비저닝**: 첫 로그인 시 팀 생성 및 역할 할당
- **관리자 패널**: 팀 관리, 정책 설정, 사용량 분석
- **세션 관리**: 설정 가능한 TTL을 가진 Redis 기반
- **웹 UI**: 사용자 대시보드, API 키 관리, JWT 토큰 생성
- 자세한 아키텍처는 [docs/SSO_SERVICE.md](docs/SSO_SERVICE.md) 참조

### 2. 계층적 정책 검증 및 RPM 스로틀링

**3가지 적용 모드:**

1. **BLOCK 모드** (기본값)
   - HTTP 429 반환 및 명확한 에러 메시지
   - 코딩 에이전트가 사용자에게 즉시 에러 표시

2. **FALLBACK 모드**
   - 폴백 모델로 전환 (예: `claude-3-haiku-20240307`)
   - 비용 절감으로 서비스 가용성 유지

3. **RPM_THROTTLE 모드**
   - 일일 토큰 버킷 초과 시, 분당 N개 요청으로 스로틀링
   - 제어된 속도로 계속 사용 허용
   - 기본값: 분당 12개 요청
   - 비용 제어하면서 서비스 완전 중단 방지

**정책 해결 계층**: 에이전트 → 팀 → 사용자 → 기본값
- **에이전트**: 에이전트별 재정의 (예: Roo Code에 다른 한도)
- **팀**: 팀 기반 정책 (엔지니어링, 마케팅 등)
- **사용자**: 개별 사용자 정책
- **기본값**: 시스템 전체 폴백 정책

자세한 팀 관리는 [docs/TEAM_MANAGEMENT.md](docs/TEAM_MANAGEMENT.md) 참조

### 2.5. Admin Dashboard (신규 ⭐)

**웹 기반 관리 인터페이스**
- **모델 관리**: LLM 모델 CRUD (Create/Read/Update/Delete)
  - DataTables.js 기반 UI (검색/정렬/페이지네이션)
  - 실시간 활성화/비활성화 토글
  - 모델 상세 정보 편집 (가격, 토큰 한도, 기능 지원)
- **자동 동기화**: PostgreSQL NOTIFY 트리거로 config.yaml 자동 재빌드
  - 모델 변경 시 즉시 반영 (재시작 불필요)
  - Background listener (`auto_sync_models.py`)
- **RESTful API**: SPA-ready 아키텍처
  - `/api/v1/admin/models` - 7개 엔드포인트
  - OpenAPI 문서 자동 생성
- **Admin 전용**: sys_admin 역할 필요

**접속**: http://localhost:8001/admin/dashboard

자세한 가이드: [docs/ADMIN_DASHBOARD.md](docs/ADMIN_DASHBOARD.md) ⭐

### 3. Cold Start 방지

- **분산 락**: 동시 버킷 초기화 방지
- **분산 만료**: 버킷이 무작위 시간에 만료 (23:50-23:59)
- **워밍업 크론 작업**: Kubernetes CronJob이 매일 23:50에 버킷 사전 초기화
- **비동기 전송**: 이전 버킷 값을 새 버킷으로 전송

### 4. 스트리밍 인식 토큰 카운팅

- 100% 스트리밍 응답을 올바르게 처리
- LiteLLM 응답 객체에서 사용량 추출
- 원자적 Redis INCRBY 작업
- TTL 기반 키 만료 (자동 정리)

### 5. 비동기 로깅 파이프라인

**아키텍처: LiteLLM → Kafka → ClickHouse + PostgreSQL**

- **LiteLLM**: Kafka에 직접 JSON 로그 전송 (DB I/O 없음)
- **Kafka**: 피크 140 TPS, 최대 465 TPS를 위한 12개 파티션의 메시지 큐
- **ClickHouse Worker**: 프롬프트 포함 전체 로그 저장 (분석용, batch: 1000)
- **PostgreSQL Worker**: Kafka 소비, PostgreSQL에 메타데이터 기록 (결제용, batch: 100)

**장점:**
- LiteLLM 프록시에서 I/O 오버헤드 제로
- Kafka 버퍼링을 통한 백프레셔 처리
- ClickHouse OLAP으로 고속 분석 쿼리
- 분석용(ClickHouse)과 결제용(PostgreSQL) 별도 저장소
- 수평 확장 가능한 Worker 아키텍처

### 6. 성능 최적화 및 확장성

**10,000+ 동시 사용자 지원:**

**Redis Cluster (수평 확장)**
- **6노드 클러스터**: 3 masters + 3 replicas
- **자동 샤딩**: 16,384 hash slots
- **고가용성**: 자동 페일오버, PodDisruptionBudget
- **읽기 확장**: replica에서 읽기 지원
- **연결 풀**: 600 connections (노드당 100)
- **Staggered Expiration**: Thundering herd 방지
- 배포: `./k8s/deploy-redis-cluster.sh deploy && init`
- 문서: [docs/redis-cluster.md](docs/redis-cluster.md) ⭐

**Kafka Workers (비동기 데이터 처리)**
- **PostgreSQL Worker**: Billing 데이터 (batch: 100 events)
- **ClickHouse Worker**: Analytics 데이터 (batch: 1000 events)
- **이벤트 라우팅**: 7가지 이벤트 타입 처리
- **수평 확장**: HPA (2-20 replicas)
- **신뢰성**: Manual offset commit, graceful shutdown
- 문서: [workers/README.md](workers/README.md) ⭐

**기타 최적화**
- PostgreSQL 연결 풀링 (최소: 10, 최대: 50)
- 비동기 로깅 파이프라인 (논블로킹)
- 가용성을 위한 Fail-open 전략
- 피크 트래픽을 위한 Kafka 버퍼링

## 📖 문서

### 빠른 링크

- **[문서 인덱스](docs/DOCS.md)** - 전체 문서 가이드
- **[정책 시스템](docs/정책_POLICIES.md)** - 토큰/비용 제한, RPM, PEAK 정책 ⭐ 신규
- **[로그 구조](docs/로그_LOGS.md)** - token_usage_logs 스키마 및 쿼리 ⭐ 신규
- **[프로바이더 설정 가이드](config/README.md)** - LLM 프로바이더 관리 ⭐ 신규
- **[Redis Cluster 가이드](docs/redis-cluster.md)** - 10K+ 사용자 확장 가이드 ⭐ 신규
- **[Kafka Workers 가이드](workers/README.md)** - 비동기 데이터 처리 ⭐ 신규
- **[인증 아키텍처](docs/AUTHENTICATION_ARCHITECTURE.md)** - Custom Callback & JWT 인증 설계 ⭐ 신규
- **[SSO 서비스 가이드](docs/SSO_SERVICE.md)** - SSO 통합 및 JWT 아키텍처
- **[팀 관리](docs/TEAM_MANAGEMENT.md)** - 팀 기반 정책 및 권한
- **[다음 단계](docs/NEXT_STEPS.md)** - 배포 체크리스트 및 프로덕션 설정
- **[Docker Compose 가이드](docs/DOCKER_COMPOSE_GUIDE.md)** - 로컬 개발 환경 설정
- **[통합 기능](docs/INTEGRATED_FEATURES.md)** - 기능 문서
- **[아키텍처 상세](docs/ENTERPRISE_ARCHITECTURE.md)** - 시스템 설계
- **[성능 가이드](docs/PERFORMANCE.md)** - 최적화 팁
- **[확장 가이드](docs/SCALING.md)** - 수평 확장
- **[로그 저장소 비교](docs/LOG_STORAGE_COMPARISON.md)** - ClickHouse를 사용하는 이유
- **[자원 요구사항](docs/RESOURCE_REQUIREMENTS.md)** - 프로덕션 배포 자원 산출 (96 vCPU, 164GB)

### 주요 명령어

```bash
# 모든 서비스 시작
docker-compose up -d

# 로그 보기
docker-compose logs -f auth-service
docker-compose logs -f litellm

# 서비스 상태 확인
curl http://localhost:8000/health
curl http://localhost:4000/health/liveliness

# Redis 접근
docker-compose exec redis redis-cli

# PostgreSQL 접근
docker-compose exec postgres psql -U postgres -d llm_gateway

# 모든 서비스 중지
docker-compose down

# 볼륨 포함 중지 및 삭제
docker-compose down -v
```

## ⚙️ 설정

### 속도 제한 정책

관리자는 웹 UI를 통해 속도 제한을 설정할 수 있습니다:

1. 관리자로 로그인 (역할: `proxy_admin`)
2. 관리자 패널로 이동
3. 정책 업데이트:
   - **일일 토큰 버킷**: 예: 6,000,000 토큰
   - **RPM 제한**: 예: 분당 12개 요청 (초과 시)
4. 적용 시점 선택:
   - **즉시 적용**: 즉각 효과
   - **자정 예약**: 다음 날 시작 시 적용

### 관리자 작업 (API)

**UC 2.1: 사용자 한도 업데이트 (즉시 효과)**
```bash
# 사용자의 일일 한도를 즉시 증가
curl -X POST http://localhost:8000/admin/users/{user_id}/update-limit \
  -H "Cookie: session_id=<admin_session>" \
  -d "daily_limit=10000000"

# 응답: {"message": "✅ 일일 한도가 10,000,000 토큰으로 업데이트되었습니다"}
# 캐시가 자동으로 무효화됨 - 다음 요청부터 적용!
```

**UC 2.2: 사용자 차단 (킬 스위치)**
```bash
# 악의적인 사용자 즉시 차단
curl -X POST http://localhost:8000/admin/users/{user_id}/block \
  -H "Cookie: session_id=<admin_session>" \
  -d "reason=의심스러운 API 사용 패턴 감지"

# 응답: {"message": "✅ 사용자가 성공적으로 차단되었습니다"}
# 다음 인증 시도 시 사용자 거부됨

# 사용자 차단 해제
curl -X POST http://localhost:8000/admin/users/{user_id}/unblock \
  -H "Cookie: session_id=<admin_session>"
```

**사용자 캐시 무효화 (정책 강제 새로고침)**
```bash
# 수동 DB 변경 후 즉시 정책 새로고침 강제
curl -X POST http://localhost:8000/admin/users/{user_id}/invalidate-cache \
  -H "Cookie: session_id=<admin_session>"

# 응답: {
#   "message": "user123의 캐시가 무효화되었습니다",
#   "details": {
#     "policy_cache_deleted": true,
#     "auth_cache_deleted": 5
#   }
# }
```

### 모니터링 및 분석 (UC 2.3)

**Kibana 대시보드**

http://localhost:5601에서 Kibana에 접속하여 실시간 분석:

1. **인덱스 패턴 생성**
   - 관리 → 스택 관리 → 인덱스 패턴으로 이동
   - 패턴 생성: `litellm-logs-*`
   - 시간 필드 선택: `timestamp`

2. **샘플 쿼리**
   ```
   # 토큰 사용량 상위 10명 사용자
   user_id: * | stats sum(tokens.total) by user_id

   # 부서별 사용량 (team_id 사용 가능 시)
   team_id: * | stats sum(tokens.total) by team_id

   # 모델 사용량 분석
   model: * | stats count() by model

   # 시간별 TPS
   timestamp: [now-24h TO now] | date_histogram field:timestamp interval:1h
   ```

3. **시각화 예제**
   - **파이 차트**: 사용자별 토큰 사용량
   - **선 차트**: 시간별 TPS
   - **바 차트**: 모델별 비용
   - **데이터 테이블**: 최근 스로틀된 요청 (rpm_throttled: true)

### SSO 설정 (프로덕션)

**1. JWT 키 페어 생성 (RS256)**

```bash
# JWT 서명을 위한 RSA 4096비트 키 페어 생성
bash scripts/generate_jwt_keys.sh

# 다음 파일들이 생성됩니다:
# - keys/jwt-private.pem (SSO 서비스 전용 - 안전하게 보관!)
# - keys/jwt-public.pem (Proxy 서비스)
# - keys/jwks.json (JWKS 형식의 공개 키)
```

**2. 환경 변수 설정**

`.env` 파일 편집:

```bash
# SSO 서비스 설정
SSO_MOCK=false
SSO_AUTHORIZE_URL=https://your-idp.com/oauth2/authorize
SSO_TOKEN_URL=https://your-idp.com/oauth2/token
SSO_USERINFO_URL=https://your-idp.com/oauth2/userinfo
SSO_CLIENT_ID=your_client_id
SSO_CLIENT_SECRET=your_client_secret

# JWT 설정 (SSO 서비스)
JWT_PRIVATE_KEY_FILE=/app/keys/jwt-private.pem
JWT_JWKS_FILE=/app/keys/jwks.json
JWT_ALGORITHM=RS256
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy

# JWT 설정 (Proxy 서비스)
JWT_PUBLIC_KEY_FILE=/app/keys/jwt-public.pem
# 또는 JWKS 엔드포인트 사용:
JWT_JWKS_URL=http://auth-service:8000/.well-known/jwks.json
```

자세한 SSO 통합 가이드는 [docs/SSO_SERVICE.md](docs/SSO_SERVICE.md) 참조

### LLM 프로바이더 및 모델 설정

**중요**: `config.yaml`은 자동 생성됩니다. 직접 편집하지 마세요!

프로젝트는 **모듈식 프로바이더 설정 시스템**을 사용합니다:

```
config/
├── providers/              # 프로바이더별 모델 정의
│   ├── anthropic.yaml      # Claude models (5 models)
│   ├── openai.yaml         # GPT models (7 models)
│   ├── deepseek.yaml       # DeepSeek models (2 models)
│   ├── zhipu.yaml          # GLM models (5 models)
│   ├── google.yaml         # Gemini models (4 models)
│   ├── alibaba.yaml        # Qwen models (5 models)
│   ├── baidu.yaml          # ERNIE models (4 models)
│   └── moonshot.yaml       # Kimi models (3 models)
├── enabled.yaml            # 활성화할 프로바이더 목록
├── litellm_settings.yaml   # LiteLLM 공통 설정
└── build_config.py         # config.yaml 생성 스크립트
```

#### 빠른 시작

**1. 프로바이더 활성화**

`config/enabled.yaml` 편집:
```yaml
providers:
  anthropic:
    enabled: true     # Claude models 활성화

  openai:
    enabled: true     # GPT models 활성화

  zhipu:
    enabled: false    # GLM models 비활성화
```

**2. API 키 설정**

`.env` 또는 `.env.dev`에 API 키 추가:
```bash
# Western Providers
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-proj-...
DEEPSEEK_API_KEY=sk-...
GOOGLE_API_KEY=...

# Chinese Providers
ZHIPUAI_API_KEY=...
DASHSCOPE_API_KEY=...
BAIDU_API_KEY=...
BAIDU_SECRET_KEY=...
MOONSHOT_API_KEY=...
```

**API 키가 없으면 해당 프로바이더는 자동으로 스킵됩니다.**

**3. 프로바이더 상태 확인 (선택사항)**

```bash
python config/build_config.py --status
```

출력 예시:
```
Provider Status
======================================================================

ACTIVE (2 providers, 12 models):
  OK anthropic            [ 5 models]  API: OK
  OK openai               [ 7 models]  API: OK

INACTIVE (6 providers):
  -- zhipu                [ 5 models]  Reason: Disabled in enabled.yaml
  -- google               [ 4 models]  Reason: API key not set
  ...
```

**4. Config 생성**

```bash
python config/build_config.py
```

출력 예시:
```
LiteLLM Config Builder
==================================================
Building config from 2 enabled providers:
[OK] Loaded anthropic: 5 models
[OK] Loaded openai: 7 models

[SUCCESS] Config generated: config.yaml
          Total models: 12
[INFO] Updated status comments in config/enabled.yaml
```

`config/enabled.yaml`에 각 프로바이더 상태가 자동으로 주석으로 추가됩니다:
```yaml
providers:
  anthropic:
    enabled: true     # OK ACTIVE (5 models loaded)
  openai:
    enabled: true   # !! Skipped (API key not set)
  zhipu:
    enabled: false  # -- Available (5 models)
```

**5. 서비스 재시작**

```bash
# Docker Compose 사용 시
docker-compose restart litellm

# 또는 전체 재시작
docker-compose down && docker-compose up -d
```

#### 일반 작업

**새 프로바이더 추가하기:**
1. `config/providers/newprovider.yaml` 생성
2. `config/enabled.yaml`에 추가
3. `.env`에 API 키 추가
4. `python config/build_config.py` 실행
5. 서비스 재시작

**모델 추가/제거:**
1. `config/providers/<provider>.yaml` 편집
2. `python config/build_config.py` 실행
3. 서비스 재시작

**프로바이더 임시 비활성화:**
1. `config/enabled.yaml`에서 `enabled: false` 설정
2. `python config/build_config.py` 실행
3. 서비스 재시작

#### 지원 프로바이더

**Western Providers:**
- Anthropic (Claude 3.5 Sonnet, Haiku, Opus) - 5 models
- OpenAI (GPT-4o, o1-preview, o1-mini) - 7 models
- DeepSeek (Chat, Coder) - 2 models
- Google (Gemini 1.5 Pro, Flash) - 4 models

**Chinese Providers (中国大模型):**
- Zhipu AI (GLM-4, GLM-4-Air, GLM-4V) - 5 models
- Alibaba (Qwen-Max, Qwen-Plus, Qwen-Turbo) - 5 models
- Baidu (ERNIE-Bot-4, ERNIE-Speed) - 4 models
- Moonshot (Kimi 8K/32K/128K) - 3 models

**총 35+ 모델 지원**

자세한 가이드는 **[config/README.md](config/README.md)** 참조

## 🧪 테스트

### API 게이트웨이 테스트

```bash
# 상태 확인
curl http://localhost:4000/health/liveliness

# 채팅 완료
curl -X POST http://localhost:4000/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-3-5-sonnet-20241022",
    "messages": [{"role": "user", "content": "안녕하세요!"}],
    "max_tokens": 50
  }'
```

### RPM 스로틀링 테스트

```bash
# 테스트 스크립트 사용
python tools/test_local.py

# 또는 수동으로
# 1. 관리자 패널에서 낮은 일일 한도 설정 (예: 100 토큰)
# 2. 여러 요청으로 한도 초과
# 3. 스로틀링 확인 (분당 12개 요청)
```

### 부하 테스트

**권장: k6 사용 (performance-test/ 참조)**

```bash
# k6를 사용한 성능 테스트 (3,000 피크 동시 사용자, ~140 TPS)
cd performance-test
./run-tests.sh scenario  # 피크 부하 테스트
./run-tests.sh stress    # 전체 사용자 베이스 (10,000명, ~465 TPS)
```

**레거시: Locust (참고용)**

```bash
# Locust를 사용한 부하 테스트 (레거시, k6 사용 권장)
pip install locust
locust -f tools/locustfile.py --headless -u 140 -r 10 -t 60s --host http://localhost:4000
```

### 📝 포괄적인 테스트 스위트 (완료) ⭐

**68개 테스트** (Unit 51 + Integration 17) 완벽 구현!

| 테스트 | 개수 | 시간 | 의존성 | 실행 빈도 |
|--------|------|------|--------|----------|
| **Unit** | 51 | 0.20초 | 없음 | 매 commit |
| **Integration** | 17 | 6.8초 | Docker | 필요 시 |

#### ⚡ 빠른 시작

```bash
# 1. 단위 테스트 (가장 빠름, 항상 실행)
pytest tests/unit/ -v
# ✅ 51 passed in 0.20s

# 2. 통합 테스트 (Docker 필요)
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
pytest tests/integration/test_database_integration.py -v
# ✅ 17 passed in 6.80s (자동 cleanup)
```

#### 📊 커버리지

**Unit Tests (60개, 0.24초)**:
- ✅ 인증: JWT, SSO, RBAC, API Keys, Username (22 tests)
- ✅ Rate Limiting: 토큰/RPM 제한, 정책 (12 tests)
- ✅ 알고리즘: Redis 키, TTL, 비용 계산 (11 tests)
- ✅ 프레임워크: Mock, 비동기 (15 tests)

**Integration Tests (17개, 6.8초)**:
- ✅ PostgreSQL: CRUD, 트랜잭션 (6 tests)
- ✅ Redis: 캐싱, Rate limiting (11 tests)

**Total: 77 tests (100% passing)**

#### 📚 문서

- **[tests/TEST_GUIDE.md](tests/TEST_GUIDE.md)** - 📖 완전한 사용 가이드 (필독!)
- [tests/README.md](tests/README.md) - 빠른 시작
- [tests/UNIT_TEST_SUMMARY.md](tests/UNIT_TEST_SUMMARY.md) - 단위 테스트 상세
- [tests/INTEGRATION_TEST_STRATEGY.md](tests/INTEGRATION_TEST_STRATEGY.md) - 통합 테스트 전략

## ☸️ Kubernetes 배포

프로덕션 K8s 배포:

```bash
# 네임스페이스 및 시크릿 적용
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/secrets-example.yaml  # 먼저 편집!

# 데이터베이스 배포
kubectl apply -f k8s/postgresql.yaml
kubectl apply -f k8s/redis.yaml

# 서비스 배포
kubectl apply -f k8s/litellm.yaml
kubectl apply -f k8s/auth-service.yaml

# 인그레스 설정
kubectl apply -f k8s/ingress.yaml

# 워밍업 크론 작업 설정
kubectl apply -f k8s/warmup-cronjob.yaml
```

## 🔍 모니터링 및 디버깅

### Redis 카운터 확인

```bash
# 일일 사용량
redis-cli GET "bucket:user123:20260406"

# RPM 카운터
redis-cli GET "rpm:user123:202604061530"

# 속도 제한 설정
redis-cli GET "rate_limit:config"
```

### PostgreSQL 로그 쿼리

```sql
-- 사용자별 최근 요청
SELECT * FROM token_usage_logs
WHERE user_id = 'user123'
ORDER BY created_at DESC
LIMIT 100;

-- RPM 스로틀링 통계
SELECT
    DATE(created_at) as date,
    COUNT(*) as total_requests,
    COUNT(*) FILTER (WHERE is_throttled = TRUE) as throttled_requests
FROM token_usage_logs
WHERE user_id = 'user123'
GROUP BY DATE(created_at);
```

## 🛠️ 개발

### Docker Compose 환경 상세

프로젝트는 3가지 Docker Compose 환경을 제공합니다:

#### 1. docker-compose.dev.yml ⭐ (권장)

**용도:** 소규모로 전체 시스템 기능 확인

**특징:**
- 리소스 최소화 (CPU/메모리 제한)
- 핵심 서비스만 포함 (10개)
- UI 도구는 profile로 분리
- 개발/디버깅에 최적화

**서비스:**
```
핵심 (기본):
├─ PostgreSQL (512MB) - 사용자, 정책, 결제
├─ Redis (256MB) - 캐시, 세션
├─ Kafka + Zookeeper (1G) - 메시지 큐
├─ ClickHouse (1G) - 분석 로그
├─ LiteLLM (1G) - LLM 게이트웨이
├─ Auth Service (512MB) - 인증
├─ PostgreSQL Worker (256MB) - 결제 로그
└─ ClickHouse Worker (256MB) - 분석 로그

UI (--profile ui):
├─ Redis Commander - Redis 웹 UI
├─ pgAdmin - PostgreSQL 웹 UI
└─ Kafka UI - Kafka 관리
```

**사용법:**
```bash
# 핵심 서비스만
docker-compose -f docker-compose.dev.yml up -d

# UI 포함
docker-compose -f docker-compose.dev.yml --profile ui up -d

# 로그 확인
docker-compose -f docker-compose.dev.yml logs -f litellm

# 중지 (데이터 보존)
docker-compose -f docker-compose.dev.yml down

# 중지 및 데이터 삭제
docker-compose -f docker-compose.dev.yml down -v
```

**권장 시나리오:**
- ✅ 기능 개발 및 테스트
- ✅ 전체 시스템 동작 확인
- ✅ 통합 테스트
- ✅ 데모 환경

#### 2. docker-compose.yml (전체 프로덕션)

**용도:** 프로덕션과 동일한 전체 구성

**특징:**
- 모든 서비스 포함 (17개)
- Elasticsearch, Kibana, Vector 포함
- 모니터링 워커 포함
- 리소스 제한 없음

**추가 서비스:**
```
dev 환경 + 추가:
├─ Elasticsearch (2G) - 로그 저장
├─ Kibana - 로그 시각화
├─ Vector - 로그 수집/라우팅
├─ Batch Worker - Elasticsearch 로그
└─ Monitoring Worker - Fallback 모니터
```

**사용법:**
```bash
docker-compose up -d
```

**권장 시나리오:**
- ✅ 프로덕션 배포 전 검증
- ✅ 성능 테스트 (performance-test/)
- ✅ Kibana 대시보드 개발
- ❌ 일상 개발 (무거움)

#### 3. docker-compose.test.yml (단위 테스트)

**용도:** CI/CD 파이프라인, 빠른 테스트

**특징:**
- 최소 서비스만 (PostgreSQL, Redis)
- tmpfs 사용 (메모리 기반, 빠름)
- 데이터 영구 저장 안 함
- profile로 LiteLLM, Auth 선택 가능

**사용법:**
```bash
# 기본 (DB, Redis만)
docker-compose -f docker-compose.test.yml up -d

# 전체 (LiteLLM, Auth 포함)
docker-compose -f docker-compose.test.yml --profile full up -d
```

**권장 시나리오:**
- ✅ GitHub Actions CI/CD
- ✅ 빠른 단위 테스트
- ❌ 통합 테스트 (dev 사용)

#### 환경 비교표

| 항목 | dev | full (yml) | test |
|------|-----|------------|------|
| **서비스 수** | 10개 | 17개 | 2-4개 |
| **메모리** | ~4GB | ~8GB | ~512MB |
| **시작 시간** | ~2분 | ~5분 | ~30초 |
| **데이터 보존** | ✅ | ✅ | ❌ (tmpfs) |
| **Kafka** | ✅ | ✅ | ❌ |
| **ClickHouse** | ✅ | ✅ | ❌ |
| **Elasticsearch** | ❌ | ✅ | ❌ |
| **Kibana** | ❌ | ✅ | ❌ |
| **UI 도구** | profile | ✅ | ❌ |

### 로컬에서 인증 서비스 실행

```bash
cd auth_service

# 의존성 설치
pip install -r requirements.txt

# 환경 변수 설정
export SSO_MOCK=true
export REDIS_URL=redis://localhost:6379
export LITELLM_PROXY_URL=http://localhost:4000
export LITELLM_MASTER_KEY=sk-1234

# 애플리케이션 실행
python -m auth_service.app
```

### ClickHouse 개발 환경 관리 ⭐

**스키마 초기화 및 테스트:**

```bash
# Windows
scripts\reset_clickhouse_dev.bat           # Volume 삭제 후 재시작
scripts\verify_clickhouse_schema.bat       # group_id 스키마 검증
scripts\insert_clickhouse_test_data.bat    # 샘플 데이터 삽입 (9개 레코드)

# Linux/Mac
./scripts/reset_clickhouse_dev.sh
./scripts/verify_clickhouse_schema.sh
./scripts/insert_clickhouse_test_data.sh
```

**사용 시나리오:**
- **스키마 변경 후**: `reset_clickhouse_dev` → ClickHouse 재시작 → `verify_clickhouse_schema`
- **team_id → group_id 마이그레이션 검증**: `verify_clickhouse_schema` (team_id 발견 시 경고)
- **개발용 데이터 필요 시**: `insert_clickhouse_test_data` (llm_usage_logs, session_events 등)

**스키마 검증 출력:**
```
✅ ClickHouse container is running
📊 Checking database...
   ✓ Database: llm_gateway
📋 Checking tables...
   ✓ Table: llm_usage_logs
   ✓ Table: session_events
🔍 Verifying llm_usage_logs schema...
   ✓ Column 'group_id' found
   ✓ Column 'group_name' found
```

자세한 가이드: [scripts/README_CLICKHOUSE_DEV.md](scripts/README_CLICKHOUSE_DEV.md)

### 콜백 수정

`custom_callback.py` 편집 후:

```bash
docker-compose restart litellm
```

### 데이터베이스 스키마 변경

```bash
# 먼저 백업
docker-compose exec postgres pg_dump -U postgres llm_gateway > backup.sql

# init_db.sql 수정
# 그 다음 데이터베이스 재생성
docker-compose down -v
docker-compose up -d
```

## 🐛 문제 해결

### Docker Desktop이 실행되지 않음

```
오류: 'postgres:15-alpine' 이미지를 가져올 수 없습니다
```

**해결방법**: Docker Desktop을 시작하고 완전히 초기화될 때까지 기다립니다.

### 인증 서비스가 시작되지 않음

로그 확인:
```bash
docker-compose logs auth-service
```

일반적인 문제:
- LiteLLM에 접근할 수 없음 (LITELLM_PROXY_URL 확인)
- Redis에 접근할 수 없음 (REDIS_URL 확인)
- 환경 변수 누락

### API 키 인증 실패

1. LiteLLM 데이터베이스에 API 키가 있는지 확인
2. Authorization 헤더 형식 확인: `Bearer <key>`
3. 인증 서비스 UI를 통해 키가 생성되었는지 확인

### 속도 제한이 작동하지 않음

1. Redis 설정 확인: `redis-cli GET rate_limit:config`
2. 콜백이 로드되었는지 확인: LiteLLM 로그 확인
3. 빠르게 트리거하기 위해 낮은 한도로 테스트

## 🔐 보안 고려사항

1. **API 키 저장**: API 키를 저장하기 전에 항상 해시 처리 (SHA-256)
2. **SQL 인젝션**: 파라미터화된 쿼리 사용 (asyncpg)
3. **CSRF 보호**: 상태 변경 요청에 대한 Origin 헤더 검증
4. **세션 보안**: httponly, samesite=lax 쿠키
5. **TLS**: 프로덕션에서 HTTPS 사용
6. **환경 변수**: .env를 버전 관리에 커밋하지 말 것

## 📊 데이터베이스 스키마

전체 스키마는 `init_db.sql` 및 `migrations/002_add_team_roles_and_permissions.sql` 참조. 주요 테이블:

- `teams`: `allowed_models`, `allowed_routes`, `policy_id`를 가진 팀 정의
- `users`: `team_id`, `role` (user/team_admin/sys_admin), API 키 해시를 가진 사용자 계정
- `usage_policies`: RPM 스로틀링 지원을 포함한 재사용 가능한 한도 정책
- `agents`: 에이전트별 정책 재정의를 포함한 코딩 에이전트 정의
- `global_config`: 시스템 전체 설정
- `token_usage_logs`: 팀 및 에이전트 정보를 포함한 상세 요청 로그

**뷰:**
- `team_usage_summary`: 팀별 집계된 토큰 사용량
- `team_user_count`: 팀별 사용자 수

## 🔑 Redis 키 규칙

```
# 속도 제한
bucket:{user_id}:{YYYYMMDD}        → 일일 토큰 사용량
rpm:{user_id}:{YYYYMMDDHHMM}       → 분당 요청 수 카운터

# 세션
session:{session_id}               → 사용자 세션 데이터

# OAuth
oauth_state:{state}                → CSRF 보호 토큰

# 속도 제한 설정
rate_limit:config                  → 현재 활성 정책
rate_limit:config:pending          → 자정에 예약된 정책
```

## 🔄 데이터베이스 마이그레이션

데이터베이스 스키마 업데이트 시:

1. **먼저 데이터베이스 백업**:
```bash
docker-compose exec postgres pg_dump -U postgres llm_gateway > backup.sql
```

2. **마이그레이션 파일 검토**:
```bash
# migrations 디렉토리 확인
ls migrations/

# migrations/001_init.sql - 초기 스키마
# migrations/002_add_team_roles_and_permissions.sql - 팀 관리
```

3. **마이그레이션 적용**:
```bash
# 서비스 중지
docker-compose down

# 새 데이터베이스로 시작 (개발 환경만!)
docker-compose up -d postgres

# 수동으로 또는 init 스크립트를 통해 마이그레이션 적용
docker-compose exec postgres psql -U postgres -d llm_gateway -f /migrations/002_add_team_roles_and_permissions.sql
```

자세한 마이그레이션 가이드는 [migrations/README.md](migrations/README.md) 참조

## 📄 라이센스

MIT

## 🙋 지원

문제 발생 시:
- **LiteLLM Proxy**: https://github.com/BerriAI/litellm
- **프로젝트 이슈**: 프로젝트 저장소에 이슈 등록
- **문서**: [docs/DOCS.md](docs/DOCS.md) 참조

---

**6000-8000명의 동시 사용자와 800+ TPS 용량을 위해 구축됨** ⚡
