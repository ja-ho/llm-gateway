# Performance Testing Framework (k6)

코딩 에이전트 워크로드 기반 성능 검증 프레임워크

**부하 생성 도구**: [k6](https://k6.io/) - Go 기반 고성능 부하 테스트 도구

## 🎯 2가지 테스트 관점

### 1️⃣ OPERATIONAL PERFORMANCE (운영 예상 성능)
**목적**: 실제 운영 환경에서 예상되는 부하 검증

| 메트릭 | 목표 | 설명 |
|--------|------|------|
| 피크 동시 사용자 | **3,000명** | DAU 10,000명의 30% |
| Peak Load | **350 TPS** | 피크 시간 부하 (현실적 사용자 상태 혼합) ⭐ |
| 사용자 상태 분포 | 10% Idle, 40% Normal, 40% Active, 10% Burst | 현실적인 피크 시간 분포 |
| 분당 호출 수 (평균) | **9.8회/분** | 가중 평균 (2/8/12/16 calls/min) |

### 2️⃣ EXTREME STRESS (극한 스트레스)
**목적**: 시스템 한계 찾기, 복구 능력 검증

| 메트릭 | 목표 | 설명 |
|--------|------|------|
| 피크 동시 사용자 | **3,000명** | 모두 Burst 상태 |
| Stress Test | **800 TPS** | 전원 초집중 (16회/분) |
| 시나리오 | 신제품 출시, 긴급 핫픽스 | 극한 버스트 상황 |

## 🧮 TPS 계산 방법론

### 코딩 에이전트 특성 기반 계산

**Little's Law가 아닌 "분당 API 호출 수" 기반:**

```
TPS = 활성 사용자 수 × (분당 호출 수 / 60초)

예시 (Scenario Test):
500 TPS = 3,000 users × (10 calls/min / 60 sec)
```

**코딩 에이전트의 Agentic Loop:**
- 사용자 1명의 "버그 고쳐줘" 명령
  1. 파일 읽기 (LLM API 호출)
  2. 에러 분석 (LLM API 호출)
  3. 코드 생성 (LLM API 호출)
  4. 검증 (LLM API 호출)

**분당 호출 수 (사용자 상태별):**
- Idle (유휴): 2회/분 (문서 읽기, 회의)
- Normal (일반 개발): 8회/분
- Active (활발한 코딩): 12회/분
- Burst (초집중): 16회/분 (디버깅, 리팩토링)

**피크 시간 사용자 분포:**
- 10% Idle + 40% Normal + 40% Active + 10% Burst
- 가중 평균: 9.8회/분

## 📋 테스트 시나리오

| 테스트 | 분류 | 사용자 | 목표 TPS | 분당 호출 | 지속 시간 | 목적 |
|--------|------|--------|----------|-----------|-----------|------|
| **smoke-test** | 검증 | 10명 | ~2 | 10회 | 1분 | CI/CD 빠른 검증 |
| **scenario-test** | 🟢 운영 | 3,000명 | **350** | 9.8회 (평균) | 10분 | **피크 부하 검증** ⭐ |
| **stress-test** | 🔴 극한 | 3,000명 | **800** | 16회 (전원 Burst) | 15분 | 극한 부하 (모두 초집중) |
| **soak-test** | 🟢 운영 | 3,000명 | **350** | 9.8회 (평균) | 24시간 | 안정성, 메모리 누수 |

## 🚀 빠른 시작

### 1. k6 설치

```bash
# macOS
brew install k6

# Ubuntu/Debian
sudo gpg -k
sudo gpg --no-default-keyring --keyring /usr/share/keyrings/k6-archive-keyring.gpg --keyserver hkp://keyserver.ubuntu.com:80 --recv-keys C5AD17C747E3415A3642D57D77C6C491D6AC1D69
echo "deb [signed-by=/usr/share/keyrings/k6-archive-keyring.gpg] https://dl.k6.io/deb stable main" | sudo tee /etc/apt/sources.list.d/k6.list
sudo apt-get update
sudo apt-get install k6

# Windows (Chocolatey)
choco install k6

# Or download from: https://k6.io/docs/get-started/installation/
```

### 2. 서비스 시작

```bash
# LLM Gateway 서비스 시작 (local 테스트용)
cd ..
docker-compose up -d

# 서비스 확인
curl http://localhost:8000/health
curl http://localhost:4000/health/liveliness
```

### 3. 성능 테스트 실행

```bash
cd performance-test

# Smoke test (빠른 검증 - 1분)
./run-tests.sh smoke

# Scenario test (운영 피크 - 10분, 350 TPS) ⭐ 권장
./run-tests.sh scenario

# Stress test (극한 - 15분, 800 TPS, 전원 Burst)
./run-tests.sh stress

# Soak test (안정성 - 24시간, 350 TPS)
./run-tests.sh soak

# 모든 운영 테스트 (smoke + scenario)
./run-tests.sh all
```

### 4. 환경별 실행

```bash
# Local (기본값)
k6 run k6/scenario-test.js

# Staging
TARGET_ENV=staging k6 run k6/scenario-test.js

# Production (주의!)
TARGET_ENV=production k6 run k6/smoke-test.js
```

## 📊 성공 기준

### Operational Tests (운영)
- ✅ Scenario Test: 350 TPS 달성 (현실적 피크)
- ✅ p95 레이턴시 < 2s (LLM 응답 포함)
- ✅ 인증 오버헤드 < 10ms
- ✅ 에러율 < 0.1%

### Extreme Tests (극한)
- ✅ Stress Test: 800 TPS 달성 (전원 Burst 상태)
- ✅ 에러율 < 5% (스트레스 테스트는 완화된 기준)
- ✅ Soak Test: 24시간 메모리 누수 없음 (350 TPS 지속)

## 📁 디렉토리 구조

```
performance-test/
├── README.md                    # 이 파일
├── ANALYSIS.md                  # 성능 분석 및 계산 근거 ⭐
├── GOALS_VALIDATION.md          # 목표 vs 테스트 검증
├── config.js                    # 중앙 설정 (2가지 관점) ⭐
├── run-tests.sh                 # 테스트 실행 스크립트
│
├── k6/                          # k6 테스트 스크립트
│   ├── smoke-test.js            # Smoke test (10 users, 1분)
│   ├── scenario-test.js         # Scenario test (3,000 users, 350 TPS) ⭐
│   ├── stress-test.js           # Stress test (3,000 users, 800 TPS - 전원 Burst)
│   └── soak-test.js             # Soak test (3,000 users, 350 TPS, 24시간)
│
└── results/                     # 테스트 결과 (gitignored)
    └── YYYYMMDD_HHMMSS/
        ├── smoke-test.json
        ├── scenario-test.json
        ├── burst-test.json
        ├── stress-test.json
        └── soak-test.json
```

## 🎓 Best Practices

### 1. 코딩 에이전트 특성 반영
```javascript
// 분당 10회 호출 = 6초 think time
export default function () {
  http.post('/v1/chat/completions', ...);
  sleep(randomIntBetween(3, 8));  // 평균 6초
}
```

### 2. JWT 토큰 캐싱
```javascript
// Good: 토큰 재사용
let cachedToken = null;
if (!cachedToken) {
  cachedToken = getToken();
}
```

### 3. 점진적 부하 증가
```javascript
stages: [
  { duration: '2m', target: 1000 },   // Ramp up
  { duration: '5m', target: 1000 },   // Steady state
  { duration: '1m', target: 0 },      // Ramp down
]
```

## 🔗 참고 자료

- [k6 Documentation](https://k6.io/docs/)
- [k6 Examples](https://k6.io/docs/examples/)
- [ANALYSIS.md](ANALYSIS.md) - 상세 계산 근거
- [GOALS_VALIDATION.md](GOALS_VALIDATION.md) - 목표 검증

## 📝 다음 단계

1. **초기 검증**: `./run-tests.sh smoke` (1분)
2. **운영 검증**: `./run-tests.sh scenario` (10분, 350 TPS) ⭐
3. **극한 검증**: `./run-tests.sh stress` (15분, 800 TPS - 전원 Burst)
4. **배포 전**: `./run-tests.sh soak` (24시간, 350 TPS)
