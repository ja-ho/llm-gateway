# LLM Gateway 테스트 가이드

> 완벽한 테스트 커버리지: Unit Tests (51개) + Integration Tests (17개)

## 📊 테스트 개요

| 테스트 타입 | 개수 | 실행 시간 | 의존성 | 권장 빈도 |
|------------|------|----------|--------|----------|
| **Unit Tests** | 51개 | 0.20초 | 없음 | 매 commit |
| **Integration Tests** | 17개 | 6.8초 | Docker | 필요 시 |

---

## ⚡ 빠른 시작

### 1. Unit Tests (가장 빠름, 항상 실행)

```bash
# 모든 단위 테스트 실행
pytest tests/unit/ -v

# 실행 시간: 0.20초
# 의존성: 없음 (pure mock)
# 커버리지: JWT, Rate limiting, RBAC, 정책 관리
```

**결과 예시**:
```
========================= 51 passed in 0.20s =========================
```

### 2. Integration Tests (Docker 필요)

```bash
# 1단계: Docker Desktop 실행

# 2단계: 테스트 서비스 시작
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test

# 3단계: 통합 테스트 실행 (자동 cleanup)
pytest tests/integration/test_database_integration.py -v

# 실행 시간: 6.8초
# 의존성: PostgreSQL, Redis (Docker)
# 커버리지: 실제 DB 연동, Redis 캐싱, Rate limiting
```

**결과 예시**:
```
========================= 17 passed in 6.80s =========================
🧹 Test services cleaned up
```

---

## 📁 테스트 구조

```
tests/
├── conftest.py                          # 공통 fixtures
├── pytest.ini                           # pytest 설정
├── requirements.txt                     # 테스트 의존성
├── docker-compose.test.yml              # 테스트용 Docker 환경
│
├── unit/                                # ✅ 50 tests (0.23s)
│   ├── test_auth_logic.py               # JWT, SSO, RBAC (13 tests)
│   ├── test_ratelimit_logic.py          # Rate limiting (12 tests)
│   ├── test_real_code.py                # 프로덕션 알고리즘 (10 tests)
│   └── test_basic.py                    # 프레임워크 검증 (15 tests)
│
├── integration/                         # ✅ 17 tests (6.8s)
│   ├── conftest.py                      # Docker fixtures
│   ├── test_database_integration.py     # PostgreSQL + Redis
│   └── test_fullstack_integration.py    # 전체 스택 (향후)
│
└── 📚 문서/
    ├── TEST_GUIDE.md                    # 이 파일
    ├── UNIT_TEST_SUMMARY.md             # 단위 테스트 상세
    └── INTEGRATION_TEST_STRATEGY.md     # 통합 테스트 전략
```

---

## 🎯 Unit Tests 상세

### 실행 방법

```bash
# 전체 실행
pytest tests/unit/ -v

# 특정 컴포넌트만
pytest tests/unit/test_auth_logic.py -v
pytest tests/unit/test_ratelimit_logic.py -v

# 마커로 필터링
pytest -m auth -v                # 인증 테스트만
pytest -m rate_limit -v          # Rate limiting만
pytest -m policy -v              # 정책 관리만
```

### 커버리지 (51 tests)

#### 1. 인증 로직 (13 tests)
- **JWT**: 페이로드 구조, RS256 서명, 만료 체크
- **SSO**: 사용자 프로비저닝, 이메일 도메인 검증
- **RBAC**: 권한 매핑, 역할 계층
- **API Keys**: 생성, 해싱, 검증 플로우

#### 2. Rate Limiting (12 tests)
- **토큰 제한**: 일일 토큰 체크, 사용량 증가
- **RPM 스로틀링**: 분당 요청 수 체크, 카운터
- **정책 모드**: BLOCK, FALLBACK, RPM_THROTTLE
- **시간 기반**: 스케줄 파싱, 시간대별 정책

#### 3. 프로덕션 알고리즘 (11 tests)
- Redis 키 포맷 검증
- Staggered TTL (thundering herd 방지)
- 비용 계산 (Claude 가격)
- Rate limiter 설정 검증

#### 4. 프레임워크 (15 tests)
- Pytest 작동 검증
- Mock fixtures
- 비동기 함수 지원

### 특징
- ✅ **의존성 없음**: Docker, Redis, PostgreSQL 불필요
- ✅ **빠른 실행**: 0.23초
- ✅ **Mock 기반**: 순수 로직 검증

---

## 🔧 Integration Tests 상세

### 실행 방법

```bash
# 1. Docker Desktop 실행 확인
docker ps

# 2. 테스트 서비스 시작
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test

# 3. 통합 테스트 실행
pytest tests/integration/test_database_integration.py -v

# 테스트 후 자동 cleanup (docker-compose down -v)
```

### 커버리지 (17 tests)

#### PostgreSQL 테스트 (6 tests)
- ✅ 데이터베이스 연결
- ✅ 테이블 스키마 검증 (users, teams)
- ✅ CRUD 연산 (생성, 조회, 업데이트)
- ✅ 트랜잭션 롤백

#### Redis 테스트 (11 tests)
- ✅ Redis 연결
- ✅ 기본 연산 (SET, GET, INCR)
- ✅ 고급 연산 (Hash, List, Pipeline)
- ✅ 키 만료 (TTL)
- ✅ 일일 토큰 사용량 추적
- ✅ RPM 카운터
- ✅ 정책 캐싱
- ✅ Staggered TTL

### 특징
- ✅ **실제 서비스**: 진짜 PostgreSQL, Redis 사용
- ✅ **자동 Cleanup**: 테스트 후 자동으로 서비스 정리
- ✅ **격리된 환경**: 별도 포트 (5433, 6380)
- ✅ **빠른 시작**: tmpfs 사용으로 디스크 I/O 없음

---

## 📝 실전 사용 시나리오

### 시나리오 1: 로컬 개발 중

```bash
# 매 코드 변경마다
pytest tests/unit/ -v

# 0.23초만에 50개 테스트 완료!
```

### 시나리오 2: DB 로직 추가/수정

```bash
# 1. Unit test로 로직 검증
pytest tests/unit/test_ratelimit_logic.py -v

# 2. 실제 DB로 통합 검증
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
pytest tests/integration/test_database_integration.py::TestRateLimitingIntegration -v
```

### 시나리오 3: PR 전 전체 검증

```bash
# 1. Unit tests
pytest tests/unit/ -v

# 2. Integration tests
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
pytest tests/integration/test_database_integration.py -v

# 총 소요 시간: ~10초
```

---

## 🎨 마커 사용법

pytest는 마커로 테스트를 필터링할 수 있습니다.

```bash
# 단위 테스트만
pytest -m unit -v

# 통합 테스트만
pytest -m integration -v

# 인증 관련만
pytest -m auth -v

# Rate limiting 관련만
pytest -m rate_limit -v

# 정책 관련만
pytest -m policy -v

# 느린 테스트 제외
pytest -m "not slow" -v
```

**사용 가능한 마커**:
- `unit`: 단위 테스트
- `integration`: 통합 테스트
- `auth`: 인증/권한 관련
- `rate_limit`: Rate limiting 관련
- `policy`: 정책 관리 관련
- `slow`: 느린 테스트 (10초 이상)

---

## 🔍 커버리지 리포트

```bash
# HTML 리포트 생성
pytest tests/unit/ --cov=. --cov-report=html

# 브라우저에서 확인
# htmlcov/index.html 열기
```

---

## 🐛 트러블슈팅

### 문제 1: Integration tests 실패 (Docker 관련)

```bash
# 증상: "Cannot connect to Docker daemon"

# 해결:
1. Docker Desktop 실행 확인
2. docker ps 명령으로 Docker 작동 확인
```

### 문제 2: PostgreSQL 연결 실패

```bash
# 증상: "connection refused on port 5433"

# 해결:
docker-compose -f docker-compose.test.yml ps
# 서비스가 healthy 상태인지 확인

# 재시작
docker-compose -f docker-compose.test.yml down -v
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
```

### 문제 3: 테스트가 너무 느림

```bash
# 병렬 실행 (pytest-xdist)
pip install pytest-xdist
pytest tests/unit/ -n auto

# 빠른 테스트만
pytest -m "not slow"
```

---

## 📚 더 알아보기

- **[UNIT_TEST_SUMMARY.md](UNIT_TEST_SUMMARY.md)**: 단위 테스트 상세 커버리지
- **[INTEGRATION_TEST_STRATEGY.md](INTEGRATION_TEST_STRATEGY.md)**: 통합 테스트 전략 및 무게 평가

---

## ✅ 체크리스트

### 코드 변경 시
- [ ] Unit tests 실행 (`pytest tests/unit/ -v`)
- [ ] 새로운 기능은 테스트 추가
- [ ] 모든 테스트 통과 확인

### PR 제출 전
- [ ] Unit tests 전체 통과
- [ ] Integration tests 실행 (DB 로직 변경 시)
- [ ] 커버리지 확인

### 배포 전
- [ ] 전체 테스트 스위트 실행
- [ ] CI/CD 파이프라인 통과 확인

---

**마지막 업데이트**: 2026-04-07
**테스트 실행 시간**: Unit (0.20s) + Integration (6.8s) = **총 7초**
**총 테스트 개수**: **68개** (Unit 51 + Integration 17)
