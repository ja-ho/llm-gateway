# 통합 테스트 전략 및 평가

## ⚡ 빠른 요약

### 테스트 무게 평가

| 테스트 레벨 | 시작 시간 | 실행 시간 | 총 시간 | 추천 |
|------------|----------|----------|---------|------|
| **Unit Tests** | 0초 | 0.25초 | **0.25초** | ✅ **항상 실행** |
| **Minimal Integration** | 5-10초 | 2-5초 | **10-15초** | ✅ **자주 실행** |
| **Full Integration** | 30-60초 | 10-20초 | **60-90초** | ⚠️ **가끔 실행** |

---

## 💡 권장 전략

### 1. 로컬 개발 중 (개발자)
```bash
# 빠른 피드백
pytest tests/unit/ -v                    # 0.25초 ✅

# DB/Redis 로직 테스트 필요 시
./tests/run_integration_tests.bat minimal   # ~15초
```

### 2. PR/Merge 전 (CI/CD)
```bash
# 단위 테스트 (필수)
pytest tests/unit/ -v

# 최소 통합 테스트 (권장)
pytest tests/integration/test_database_integration.py -v
```

### 3. 배포 전 (Staging)
```bash
# 전체 통합 테스트
./tests/run_integration_tests.bat full    # ~90초
```

---

## 🎯 최적 접근법: 계층화된 테스트

### ✅ Layer 1: Unit Tests (항상 실행)
- **50 tests, 0.25초**
- Mock 기반, 의존성 없음
- 모든 commit마다 실행

### ✅ Layer 2: Database Integration (자주 실행)
- **~20 tests, 10-15초**
- PostgreSQL + Redis만 필요
- 로컬 개발 중 필요 시

### ⚠️ Layer 3: Full Stack (가끔 실행)
- **~30 tests, 60-90초**
- 전체 서비스 필요
- CI/CD, 배포 전만

---

## 🚀 빠른 시작

```bash
# Windows
tests\run_integration_tests.bat minimal   # 빠름
tests\run_integration_tests.bat full      # 느림
tests\run_integration_tests.bat cleanup   # 정리

# 단위 테스트만 (가장 빠름)
pytest tests/unit/ -v
```

---

## 🎨 테스트 파일 구조

```
tests/
├── unit/                              # ✅ 50 tests (0.25s)
│   ├── test_auth_logic.py             # JWT, RBAC
│   ├── test_ratelimit_logic.py        # Rate limiting
│   └── test_basic.py                  # Framework
│
├── integration/                       # ⚠️ 20+ tests (10-90s)
│   ├── conftest.py                    # Docker fixtures
│   ├── test_database_integration.py   # DB/Redis (빠름)
│   └── test_fullstack_integration.py  # 전체 (느림)
│
└── docker-compose.test.yml            # 테스트용 경량 Docker
```

---

## 📊 비용 vs 가치 분석

| 테스트 유형 | 시간 비용 | 발견 가능 버그 | 투자 대비 가치 |
|------------|----------|--------------|-------------|
| Unit | 매우 낮음 (0.25s) | 로직 버그 70% | ⭐⭐⭐⭐⭐ |
| Minimal Integration | 낮음 (15s) | DB 버그 20% | ⭐⭐⭐⭐ |
| Full Stack | 높음 (90s) | 통합 버그 10% | ⭐⭐⭐ |

**결론**: Unit 테스트에 집중, 통합 테스트는 선택적으로!

---

## 🔧 Docker 최적화 (이미 적용됨)

1. **tmpfs 사용** - 메모리에서 DB 실행 (디스크 I/O 없음)
2. **별도 포트** - 프로덕션과 충돌 방지 (5433, 6380, 4001)
3. **프로필 사용** - 필요한 서비스만 시작
4. **최소 리소스** - 128MB Redis, 128MB Postgres

---

## ✅ 최종 권장사항

### 개발 중
```bash
pytest tests/unit/ -v     # 매 변경마다
```

### PR 전
```bash
pytest tests/unit/ -v
pytest tests/integration/test_database_integration.py -v
```

### 배포 전 (CI/CD)
```bash
pytest tests/unit/ -v
./tests/run_integration_tests.bat full
```

**핵심**: 통합 테스트는 무겁다. 단위 테스트가 80% 커버.
