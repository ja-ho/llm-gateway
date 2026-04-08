# LLM Gateway Tests

> 완벽한 테스트 커버리지: 68개 테스트 (Unit 51 + Integration 17)

## ⚡ 빠른 시작

### Unit Tests (0.24초, 의존성 없음)

```bash
pytest tests/unit/ -v
```

**결과**: ✅ 60 passed in 0.24s

### Integration Tests (6.8초, Docker 필요)

```bash
# 1. 서비스 시작
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test

# 2. 테스트 실행 (자동 cleanup)
pytest tests/integration/test_database_integration.py -v
```

**결과**: ✅ 17 passed in 6.80s

---

## 📁 테스트 구조

```
tests/
├── unit/                    # ✅ 60 tests (0.24s) - Mock 기반
│   ├── test_auth_logic.py          # JWT, SSO, RBAC, Username (22)
│   ├── test_ratelimit_logic.py     # Rate limiting (12)
│   ├── test_real_code.py           # 알고리즘 검증 (11)
│   └── test_basic.py               # 프레임워크 (15)
│
├── integration/             # ✅ 17 tests (6.8s) - Docker 기반
│   └── test_database_integration.py    # PostgreSQL + Redis
│
└── 📚 문서/
    ├── TEST_GUIDE.md               # 📖 전체 가이드 (상세!)
    ├── UNIT_TEST_SUMMARY.md        # 단위 테스트 커버리지
    └── INTEGRATION_TEST_STRATEGY.md # 통합 테스트 전략
```

---

## 📖 전체 가이드

**자세한 내용은 [TEST_GUIDE.md](TEST_GUIDE.md)를 참조하세요!**

- 테스트 실행 방법
- 마커 사용법
- 커버리지 상세
- 트러블슈팅
- 실전 시나리오

---

## 🎯 권장 워크플로우

### 로컬 개발 중
```bash
pytest tests/unit/ -v              # 매 commit마다 (0.23초)
```

### DB 로직 수정 시
```bash
pytest tests/unit/ -v              # 먼저 로직 검증
pytest tests/integration/ -v       # 실제 DB로 검증
```

### PR 전
```bash
pytest tests/unit/ -v
pytest tests/integration/test_database_integration.py -v
# 총 소요: ~10초
```

---

## 📊 테스트 커버리지

| 컴포넌트 | Unit Tests | Integration Tests |
|---------|-----------|-------------------|
| **인증 (JWT, SSO, RBAC, Username)** | 22 tests | - |
| **Rate Limiting** | 12 tests | 4 tests |
| **정책 관리** | - | - |
| **PostgreSQL** | - | 6 tests |
| **Redis** | - | 7 tests |
| **프레임워크** | 15 tests | - |
| **프로덕션 알고리즘** | 11 tests | - |

**총**: 60 unit + 17 integration = **77 tests**

---

## 🔧 설정

### 의존성 설치

```bash
pip install -r tests/requirements.txt
```

### Docker 환경 (Integration tests용)

```bash
# 서비스 시작
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test

# 서비스 중지 및 삭제
docker-compose -f docker-compose.test.yml down -v
```

---

## ✅ 현재 상태

- ✅ **Unit Tests**: 60/60 passed (100%) ⭐
- ✅ **Integration Tests**: 17/17 passed (100%)
- ✅ **자동 Cleanup**: 테스트 후 Docker 서비스 자동 정리
- ✅ **문서화**: 완벽한 가이드 및 전략 문서

---

**더 알아보기**: [TEST_GUIDE.md](TEST_GUIDE.md)
