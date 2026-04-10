# 문서 인덱스

엔터프라이즈 LLM 게이트웨이의 전체 문서입니다.

## 📖 시작하기

**프로젝트가 처음이신 분들은 여기서 시작하세요:**

1. **[README.md](../README.md)** - 메인 문서 ⭐
   - 빠른 시작 가이드
   - 아키텍처 개요
   - 설치 및 구성
   - 테스트 및 문제 해결

2. **[DOCKER_COMPOSE_GUIDE.md](DOCKER_COMPOSE_GUIDE.md)** - 로컬 개발
   - Docker Compose 설정
   - 개발 워크플로우
   - 일반적인 시나리오
   - 디버깅 및 모니터링

## 🚀 기능 문서

3. **[SSO_SERVICE.md](SSO_SERVICE.md)** - SSO 통합 및 JWT 아키텍처 ⭐
   - 서비스 분리 (SSO + Proxy)
   - JWT 강화 전략
   - 외부 SSO 통합 (Keycloak, Azure AD, Okta)
   - 사용자 자동 프로비저닝
   - 환경 설정

4. **[TEAM_MANAGEMENT.md](TEAM_MANAGEMENT.md)** - 팀 기반 정책 ⭐
   - 팀 생성 및 관리
   - 역할 기반 접근 제어 (RBAC)
   - 정책 계층 (에이전트 → 팀 → 사용자 → 기본값)
   - 에이전트 기반 정책

5. **[USE_CASE_VALIDATION.md](USE_CASE_VALIDATION.md)** - 사용 사례 검증
   - 에이전트 기반 정책 관리
   - 팀 기반 토큰 관리
   - API 권한 제어

6. **[INTEGRATED_FEATURES.md](INTEGRATED_FEATURES.md)** - 전체 기능 가이드
   - 인증 서비스 (SSO + 웹 UI)
   - RPM 스로틀링 모드
   - API 검색 (api.json)
   - Kubernetes 배포

## 🏗️ 아키텍처 및 성능

7. **[AUTHENTICATION_ARCHITECTURE.md](AUTHENTICATION_ARCHITECTURE.md)** - 인증 아키텍처 설계 ⭐ 신규
   - Custom Callback vs LiteLLM 기본 인증
   - DB 접근 최소화 전략 (Redis 캐싱)
   - JWT Stateless 인증 구현
   - 성능 비교 (50ms → 2ms, 25배 향상)
   - LiteLLM DB 사용 전략

8. **[ENTERPRISE_ARCHITECTURE.md](ENTERPRISE_ARCHITECTURE.md)** - 상세 아키텍처
   - 시스템 설계 원칙
   - 컴포넌트 상호작용
   - 데이터 흐름도
   - 설계 결정사항

9. **[PERFORMANCE.md](PERFORMANCE.md)** - 성능 최적화
   - 연결 풀링 전략
   - Redis 최적화
   - 데이터베이스 튜닝
   - 스트리밍 효율성
   - 벤치마킹 결과

10. **[SCALING.md](SCALING.md)** - 확장 가이드
    - 수평 확장 전략
    - 로드 밸런싱 구성
    - 고가용성 설정
    - 6000-8000명 동시 사용자를 위한 용량 계획

## 📋 배포 및 운영

11. **[NEXT_STEPS.md](NEXT_STEPS.md)** - 프로덕션 배포 체크리스트
    - P0: 중요한 배포 작업
    - P1: 중요한 개선사항
    - P2: 선택적 기능
    - JWT 키 생성
    - 환경 설정

## 💻 인프라 및 배포

12. **[RESOURCE_REQUIREMENTS.md](RESOURCE_REQUIREMENTS.md)** - 자원 요구사항 산출 ⭐
    - 코딩 에이전트 워크로드 분석
    - Gemini 방법론 검증 (95-100 cores, 170GB RAM)
    - AWS 비용 산출 ($3,990/월, Gemini 최적화 적용)
    - 확장 계획 (200 TPS → 5,000 TPS)
    - 비용 절감 전략 (60% 절감 가능)

## 🧪 테스트 및 품질 보증

13. **[tests/README.md](../tests/README.md)** - 포괄적인 테스트 스위트 ⭐
    - Unit tests: JWT, SSO, rate limiting, policies
    - Integration tests: Fallback monitoring, cost reports, schedule API
    - E2E tests: Complete user flows
    - Pytest 사용법 및 가이드
    - 커버리지 리포트 생성

## 💡 미래 개선 사항

14. **[LOG_STORAGE_COMPARISON.md](LOG_STORAGE_COMPARISON.md)** - 로그 저장소 비교
    - Elasticsearch vs ClickHouse 상세 비교
    - 비용 분석 (83% 절감 가능)
    - 성능 벤치마크
    - 마이그레이션 전략
    - 추후 검토 항목

## 📂 프로젝트 구조

```
llm-gateway/
├── README.md                          # ⭐ 여기서 시작
├── docker-compose.yml                 # 로컬 개발
├── config.yaml                        # LiteLLM 설정
├── init_db.sql                        # 데이터베이스 스키마
│
├── auth_service/                      # 🔐 모듈식 인증 서비스
│   ├── config.py                      # 설정
│   ├── models/                        # 데이터 모델
│   ├── services/                      # 비즈니스 로직
│   ├── routers/                       # API 라우트
│   ├── utils/                         # 유틸리티
│   ├── dependencies.py                # FastAPI 의존성
│   └── app.py                         # 메인 앱
│
├── custom_callback.py                 # 🎯 LiteLLM 콜백
├── redis_manager.py                   # Redis 작업
├── database.py                        # PostgreSQL 작업
├── litellm_jwt_auth.py                # JWT 인증
├── api.json                           # 모델 검색
│
├── docs/                              # 📚 문서
│   ├── DOCS.md                        # 이 파일
│   ├── AUTHENTICATION_ARCHITECTURE.md # 인증 아키텍처 ⭐ 신규
│   ├── SSO_SERVICE.md                 # SSO 통합 가이드 ⭐
│   ├── TEAM_MANAGEMENT.md             # 팀 정책 ⭐
│   ├── USE_CASE_VALIDATION.md         # 사용 사례 검증
│   ├── NEXT_STEPS.md                  # 배포 체크리스트
│   ├── DOCKER_COMPOSE_GUIDE.md
│   ├── INTEGRATED_FEATURES.md
│   ├── ENTERPRISE_ARCHITECTURE.md
│   ├── PERFORMANCE.md
│   ├── SCALING.md
│   └── LOG_STORAGE_COMPARISON.md      # 로그 저장소 비교 💡
│
├── migrations/                        # 🔄 데이터베이스 마이그레이션
│   ├── README.md
│   ├── 001_init.sql
│   └── 002_add_team_roles_and_permissions.sql
│
├── scripts/                           # 🔧 헬퍼 스크립트
│   ├── start.bat                      # 서비스 시작
│   ├── stop.bat                       # 서비스 중지
│   ├── test.bat                       # 테스트 실행
│   └── 실행방법.txt                   # 빠른 가이드 (한글)
│
├── tools/                             # 🛠️ 유틸리티 및 헬퍼 스크립트
│   ├── hash_api_key.py                # 해시 생성기
│   ├── warmup_cron.py                 # K8s 워밍업 작업
│   ├── batch_worker.py                # 결제용 Kafka 컨슈머
│   ├── test_gateway.py                # 레거시 게이트웨이 테스트
│   ├── test_local.py                  # 레거시 로컬 테스트
│   ├── fallback_monitor.py            # Slack 알림 모니터 (P1)
│   ├── monthly_cost_report.py         # 월간 비용 리포트 (P1)
│   └── locustfile.py                  # 부하 테스트 (P2)
│
├── tests/                             # 🧪 포괄적인 테스트 스위트 ⭐
│   ├── conftest.py                    # Pytest fixtures
│   ├── pytest.ini                     # Pytest 설정
│   ├── requirements.txt               # 테스트 의존성
│   ├── README.md                      # 테스트 가이드
│   ├── unit/                          # 단위 테스트
│   ├── integration/                   # 통합 테스트
│   └── e2e/                           # E2E 테스트
│
└── k8s/                               # ☸️ Kubernetes
    ├── namespace.yaml
    ├── secrets-example.yaml
    ├── postgresql.yaml
    ├── redis.yaml
    ├── litellm.yaml
    ├── auth-service.yaml
    ├── ingress.yaml
    └── warmup-cronjob.yaml
```

## 🔗 빠른 참조

### 주요 명령어

```bash
# 서비스 시작
docker-compose up -d

# 로그 보기
docker-compose logs -f auth-service
docker-compose logs -f litellm

# 상태 확인
curl http://localhost:8000/health
curl http://localhost:4000/health/liveliness

# 데이터베이스 접근
docker-compose exec redis redis-cli
docker-compose exec postgres psql -U postgres -d llm_gateway

# 서비스 중지
docker-compose down
```

### 접근 지점

- **인증 서비스 (웹 UI)**: http://localhost:8000
- **LiteLLM API**: http://localhost:4000
- **Redis Commander**: http://localhost:8081
- **pgAdmin**: http://localhost:8080

### 설정 파일

- **환경 변수**: `.env` (`.env.example`에서 복사)
- **LiteLLM 모델**: `config.yaml`
- **인증 서비스**: `auth_service/config.py`
- **데이터베이스 스키마**: `init_db.sql`

### 테스트 스크립트

```bash
# API 게이트웨이 테스트
python tools/test_gateway.py

# 로컬 테스트
python tools/test_local.py

# API 키 해시 생성
python tools/hash_api_key.py

# 워밍업 작업 실행 (테스트용)
python tools/warmup_cron.py
```

## 🗺️ 문서 로드맵

### 처음 사용하는 사용자

1. 개요를 위해 [README.md](../README.md) 읽기
2. 빠른 시작 가이드 따라하기
3. 로컬 설정을 위해 [DOCKER_COMPOSE_GUIDE.md](DOCKER_COMPOSE_GUIDE.md) 검토
4. 기능을 위해 [INTEGRATED_FEATURES.md](INTEGRATED_FEATURES.md) 탐색

### 개발자

1. 인증 설계를 위해 [AUTHENTICATION_ARCHITECTURE.md](AUTHENTICATION_ARCHITECTURE.md) 읽기 ⭐
2. SSO 아키텍처를 위해 [SSO_SERVICE.md](SSO_SERVICE.md) 읽기
3. 팀 정책을 위해 [TEAM_MANAGEMENT.md](TEAM_MANAGEMENT.md) 검토
4. [ENTERPRISE_ARCHITECTURE.md](ENTERPRISE_ARCHITECTURE.md) 이해
5. `auth_service/` 모듈 구조 검토
6. 속도 제한 로직을 위해 `custom_callback.py` 학습
7. 최적화 팁을 위해 [PERFORMANCE.md](PERFORMANCE.md) 확인

### DevOps/SRE

1. 배포 전략을 위해 [SCALING.md](SCALING.md) 검토
2. Kubernetes 설정을 위해 `k8s/` 매니페스트 학습
3. 튜닝 매개변수를 위해 [PERFORMANCE.md](PERFORMANCE.md) 확인
4. 모니터링 및 로깅 설정

### 관리자

1. 인증 서비스 웹 UI 사용 (http://localhost:8000)
2. 관리자 패널을 통한 속도 제한 설정
3. Redis를 통한 사용량 모니터링 (`rate_limit:config`)
4. 상세 로그를 위한 PostgreSQL 쿼리

## 🆘 문제 해결 빠른 링크

### Docker 문제

- Docker Desktop이 실행되지 않음 → [README.md#문제-해결](../README.md#문제-해결)
- 컨테이너가 시작되지 않음 → [DOCKER_COMPOSE_GUIDE.md#문제-해결](DOCKER_COMPOSE_GUIDE.md#문제-해결)
- 볼륨 권한 오류 → 볼륨 제거: `docker-compose down -v`

### 인증 서비스 문제

- 500 오류 → 로그 확인: `docker-compose logs auth-service`
- 로그인 불가 → Redis 연결 확인
- API 키 생성 실패 → LiteLLM 연결 확인

### 속도 제한 문제

- 작동하지 않음 → Redis 설정 확인: `redis-cli GET rate_limit:config`
- 스로틀링이 트리거되지 않음 → 테스트를 위해 낮은 한도 설정
- 잘못된 카운터 → Redis 키 존재 확인

### 데이터베이스 문제

- 연결 거부됨 → PostgreSQL 실행 확인
- 스키마 오류 → 재구축: `docker-compose down -v && docker-compose up -d`
- 쿼리 느림 → `init_db.sql`에서 인덱스 확인

## 📞 지원

- **LiteLLM 문제**: https://github.com/BerriAI/litellm
- **프로젝트 문제**: 프로젝트 저장소에 이슈 등록
- **문서 업데이트**: 개선사항 PR 제출

## 📝 라이센스

MIT

---

**최신 업데이트는 항상 [README.md](../README.md)를 확인하세요** 📖
