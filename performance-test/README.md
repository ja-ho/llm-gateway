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

예시 1 (Scenario Test - 현실적 피크):
350 TPS = 3,000 users × (9.8 calls/min / 60 sec)

예시 2 (Stress Test - 극한 Burst):
800 TPS = 3,000 users × (16 calls/min / 60 sec)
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

**환경별 포트:**

| 환경 | docker-compose 파일 | Auth Service | LLM Gateway | PostgreSQL | Redis |
|------|---------------------|--------------|-------------|------------|-------|
| **Production** | `docker-compose.yml` | 8000 | 4000 | 5432 | 6379 |
| **Development** | `docker-compose.dev.yml` | 8001 | 4001 | 5435 | 6380 |
| **Test** | `docker-compose.test.yml` | 8002 | 4002 | 5433 | 6381 |

**Development 환경 시작 (권장 - 포트 충돌 방지):**
```bash
# 프로젝트 루트에서 개발 환경 시작
cd /path/to/llm-gateway
docker-compose -f docker-compose.dev.yml --env-file .env.dev up -d

# 서비스 상태 확인
docker-compose -f docker-compose.dev.yml ps

# 헬스 체크
curl http://localhost:8001/health
# 응답: {"status": "healthy"}

curl http://localhost:4001/health/liveliness
# 응답: {"status": "ok"}

# 서비스가 정상 응답하지 않으면 로그 확인
docker-compose -f docker-compose.dev.yml logs -f auth-service
docker-compose -f docker-compose.dev.yml logs -f litellm
```

**Production 환경 시작:**
```bash
# 프로덕션 스타일 (전체 스택)
docker-compose up -d

# 헬스 체크
curl http://localhost:8000/health
curl http://localhost:4000/health/liveliness
```

**서비스 준비 체크리스트:**
- ✅ Auth Service 응답 확인
- ✅ LLM Gateway 응답 확인
- ✅ PostgreSQL 실행 중
- ✅ Redis 실행 중
- ✅ (선택) 실제 LLM API 키 설정 또는 Mock 준비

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

**타겟 환경 설정 (config.js):**
```javascript
TARGETS = {
  // Local production-style (docker-compose.yml)
  local: {
    auth_url: 'http://localhost:8000',
    gateway_url: 'http://localhost:4000'
  },

  // Local development (docker-compose.dev.yml) - 포트 충돌 방지
  dev: {
    auth_url: 'http://localhost:8001',
    gateway_url: 'http://localhost:4001'
  },

  // Staging environment
  staging: {
    auth_url: 'http://staging-auth:8000',
    gateway_url: 'http://staging-gateway:4000'
  },

  // Production
  production: {
    auth_url: 'https://auth.example.com',
    gateway_url: 'https://api.example.com'
  }
}
```

**실행 방법:**
```bash
# Development 환경 (권장) - 포트 충돌 방지
TARGET_ENV=dev ./run-tests.sh scenario
# 또는
TARGET_ENV=dev k6 run k6/scenario-test.js

# Local (기본값) - Production 스타일
./run-tests.sh scenario
# 또는
k6 run k6/scenario-test.js

# Staging
TARGET_ENV=staging ./run-tests.sh scenario
# 또는
TARGET_ENV=staging k6 run k6/scenario-test.js

# Production (주의!) - smoke만 권장
TARGET_ENV=production ./run-tests.sh smoke
```

**환경 선택 가이드:**
| 환경 | docker-compose | 포트 | 권장 사용 시점 |
|------|----------------|------|----------------|
| **dev** | `docker-compose.dev.yml` | 8001, 4001 | 로컬 개발, 포트 충돌 방지 ⭐ |
| **local** | `docker-compose.yml` | 8000, 4000 | 전체 스택 테스트 |
| **staging** | 원격 | 8000, 4000 | 스테이징 배포 검증 |
| **production** | 원격 | HTTPS | 프로덕션 검증 (신중) |

**⚠️ Production 주의사항:**
- 실제 사용자에게 영향을 줄 수 있으므로 신중히 실행
- smoke-test만 실행 권장 (낮은 부하)
- 사전에 운영팀과 협의 필수
- 트래픽이 적은 시간대 선택

### 5. 선택적 시각화 스택 (InfluxDB + Grafana)

**기본 동작:**
- k6는 JSON 파일로 결과 저장
- 콘솔에 요약 출력
- **시각화 없이도 모든 기능 사용 가능**

**실시간 시각화가 필요한 경우:**

```bash
# 1. 시각화 스택 시작
cd performance-test
docker-compose up -d

# 2. InfluxDB 초기화 확인
curl http://localhost:8086/health

# 3. Grafana 접속
# http://localhost:3000
# 사용자: admin / 비밀번호: admin

# 4. k6 실행 시 InfluxDB로 메트릭 전송
k6 run --out influxdb=http://localhost:8086/k6 k6/scenario-test.js

# 5. 테스트 종료 후 스택 정리
docker-compose down
```

**Grafana 대시보드 설정:**
1. Data Sources 추가: InfluxDB (http://influxdb:8086)
2. Organization: k6
3. Token: k6-admin-token
4. Bucket: k6
5. k6 공식 대시보드 import: https://grafana.com/grafana/dashboards/2587

**언제 사용?**
- ✅ 장시간 테스트 (soak-test)에서 실시간 모니터링
- ✅ 성능 문제 디버깅 시 세부 메트릭 필요
- ✅ 다수의 테스트 결과 비교
- ❌ 일반적인 CI/CD 테스트는 JSON 결과만으로 충분

### 6. 결과 확인

**콘솔 요약 (자동 출력):**
```
📊 Test Summary:
   Total Requests: 210,000
   Chat Requests: 178,500
   Stream Requests: 21,000
   Error Rate: 0.03%
   p95 Latency: 1,234ms
   Auth Overhead p95: 8ms

✅ Scenario test PASSED: 352 TPS (target: 350)
```

**JSON 결과 파일 분석:**
```bash
# 결과 디렉토리 확인
ls -la results/

# 최신 결과 확인
ls -la results/$(ls -t results/ | head -1)

# TPS 확인
cat results/20260409_143022/scenario-test.json | jq '.metrics.http_reqs.values.rate'

# p95 레이턴시 확인
cat results/20260409_143022/scenario-test.json | jq '.metrics.http_req_duration.values["p(95)"]'

# 에러율 확인
cat results/20260409_143022/scenario-test.json | jq '.metrics.http_req_failed.values.rate'

# 전체 메트릭 확인
cat results/20260409_143022/scenario-test.json | jq '.metrics | keys'
```

**주요 메트릭:**
- `http_reqs.values.rate` - 실제 TPS
- `http_req_duration.values["p(95)"]` - p95 레이턴시
- `http_req_duration.values["p(99)"]` - p99 레이턴시
- `http_req_failed.values.rate` - 에러율
- `auth_overhead_ms.values["p(95)"]` - JWT 인증 오버헤드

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
├── README.md                    # 이 파일 (시작 가이드)
├── ANALYSIS.md                  # 성능 분석 및 계산 근거 ⭐
├── GOALS_VALIDATION.md          # 목표 vs 테스트 검증
├── config.js                    # 중앙 설정 (환경, 목표, 임계값) ⭐
├── run-tests.sh                 # 테스트 실행 스크립트
├── docker-compose.yml           # 선택적 시각화 스택 (InfluxDB + Grafana)
│
├── k6/                          # k6 테스트 스크립트
│   ├── smoke-test.js            # Smoke test (10명, 1분)
│   ├── scenario-test.js         # Scenario test (3,000명, 350 TPS) ⭐
│   ├── stress-test.js           # Stress test (3,000명, 800 TPS - 전원 Burst)
│   └── soak-test.js             # Soak test (3,000명, 350 TPS, 24시간)
│
└── results/                     # 테스트 결과 자동 저장 (gitignored)
    └── YYYYMMDD_HHMMSS/         # 실행 시간별 디렉토리
        ├── smoke-test.json
        ├── scenario-test.json
        ├── stress-test.json
        └── soak-test.json
```

## 🏗️ 인프라 아키텍처

```
┌─────────────────────────────────────────────────────────┐
│              Performance Test Framework                 │
└─────────────────────────────────────────────────────────┘
                          │
        ┌─────────────────┼─────────────────┐
        ▼                 ▼                 ▼
   ┌─────────┐      ┌──────────┐     ┌──────────┐
   │ smoke   │      │ scenario │     │ stress   │
   │ 10명    │      │ 3,000명  │     │ 3,000명  │
   │ 1분     │      │ 350 TPS  │     │ 800 TPS  │
   └─────────┘      └──────────┘     └──────────┘
        │                 │                 │
        └─────────────────┼─────────────────┘
                          ▼
                  ┌────────────────┐
                  │  config.js     │  ← 중앙 설정
                  │  - Targets     │
                  │  - Goals       │
                  │  - Thresholds  │
                  └────────────────┘
                          │
        ┌─────────────────┼─────────────────┐
        ▼                 ▼                 ▼
   ┌─────────┐      ┌──────────┐     ┌──────────┐
   │ Local   │      │ Staging  │     │ Prod     │
   │ :8000   │      │ staging- │     │ https:// │
   │ :4000   │      │ auth:8000│     │ api.com  │
   └─────────┘      └──────────┘     └──────────┘
        │                 │                 │
        └─────────────────┼─────────────────┘
                          ▼
                  ┌────────────────┐
                  │  Results       │
                  │  - JSON 파일   │
                  │  - Console     │
                  │  - InfluxDB    │  ← 선택 사항
                  └────────────────┘
```

### 핵심 구성 요소

**1. config.js (중앙 설정)**
- 환경별 타겟 URL (local/staging/production)
- 성능 목표 (350 TPS 운영, 800 TPS 극한)
- 임계값 (thresholds) 자동 pass/fail 판정
- 워크로드 패턴 (사용자 상태별 분당 호출 수)

**2. k6 테스트 스크립트**
- 각 시나리오별 독립 실행 가능
- config.js에서 설정 import
- JWT 토큰 캐싱, think time 구현
- 실시간 메트릭 수집

**3. run-tests.sh (통합 실행 스크립트)**
- 사전 검증 (k6 설치, 서비스 헬스 체크)
- 환경 변수 전달
- 결과 자동 저장
- 사용자 확인 프롬프트 (stress, soak)

**4. 결과 저장**
- JSON 형식 (타임스탬프별 디렉토리)
- 콘솔 요약 출력
- 선택적 InfluxDB 전송

## 🔄 테스트 실행 흐름

### 자동 처리 단계

```
1. 사전 검증 (run-tests.sh)
   ├─ ✅ k6 설치 확인
   ├─ ✅ Auth Service 헬스 체크 (localhost:8000)
   ├─ ✅ LLM Gateway 헬스 체크 (localhost:4000)
   └─ ✅ 결과 디렉토리 생성 (results/YYYYMMDD_HHMMSS/)

2. k6 테스트 실행
   ├─ Phase 1: Ramp Up (점진적 증가)
   │   └─ 사용자 수를 0에서 목표치까지 증가
   │
   ├─ Phase 2: Steady State (목표 부하 유지)
   │   └─ 목표 TPS 달성 및 유지
   │
   └─ Phase 3: Ramp Down (점진적 감소)
       └─ 사용자 수를 목표치에서 0으로 감소

3. 메트릭 수집 (실시간)
   ├─ HTTP 요청 수 및 TPS
   ├─ 응답 시간 (p50, p95, p99)
   ├─ 에러율
   ├─ JWT 인증 오버헤드
   └─ 사용자 정의 메트릭

4. 임계값 검증 (Thresholds)
   ├─ http_req_duration p95 < 2s
   ├─ http_req_failed rate < 0.1%
   ├─ auth_overhead_ms p95 < 10ms
   └─ Pass/Fail 자동 판정

5. 결과 저장
   ├─ JSON 파일 저장 (results/YYYYMMDD_HHMMSS/)
   ├─ 콘솔 요약 출력
   └─ Exit code 반환 (0=success, 1=failure)
```

### 시나리오별 실행 예시

**Scenario Test (350 TPS, 10분):**
```
$ ./run-tests.sh scenario

================================
Running scenario-test
================================
ℹ️  Checking if services are running...
✅ Services are running

     execution: local
        script: k6/scenario-test.js
        output: json (results/20260409_143022/scenario-test.json)

     scenarios: (100.00%) 3 scenarios, 3000 max VUs, 9m30s max duration
                ├─ chat_users: 2550 VUs (2m ramp-up, 6m steady, 1m ramp-down)
                ├─ streaming_users: 300 VUs (2m ramp-up, 6m steady, 1m ramp-down)
                └─ auth_users: 150 VUs (2m ramp-up, 6m steady, 1m ramp-down)

     running (09m00s), 0000/3000 VUs, 210000 complete and 0 interrupted

     ✓ http_req_duration..............: avg=1.2s   p(95)=1.8s   p(99)=2.5s
     ✓ http_req_failed................: 0.03%      630 of 210000
     ✓ auth_overhead_ms...............: avg=5ms    p(95)=8ms
     ✓ http_reqs......................: 352 req/s

✅ scenario-test completed successfully

📊 Test Summary:
   Total Requests: 210,000
   Expected TPS: ~350 req/s
   Actual TPS: 352 req/s
   Error Rate: 0.03%
```

### 실패 시 대응

**TPS 미달성:**
```bash
# 병목 지점 확인
cat results/YYYYMMDD_HHMMSS/scenario-test.json | jq '.metrics |
  {tps: .http_reqs.values.rate, latency: .http_req_duration.values}'

# 원인:
# - CPU/메모리 부족
# - DB 커넥션 풀 부족
# - LLM API rate limit
# - 네트워크 대역폭
```

**에러율 높음:**
```bash
# 에러 상세 확인
docker-compose logs --tail=100 litellm-proxy
docker-compose logs --tail=100 auth-service

# 일반적 원인:
# - LLM API 키 문제
# - DB 커넥션 타임아웃
# - Rate limit 초과
```

**레이턴시 높음:**
```bash
# p95, p99 레이턴시 확인
cat results/YYYYMMDD_HHMMSS/scenario-test.json | jq '
  .metrics.http_req_duration.values |
  {p95: .["p(95)"], p99: .["p(99)"], max: .max}'

# 개선 방안:
# - LLM API 응답 시간 최적화
# - DB 쿼리 최적화
# - 캐싱 활용 (Redis)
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

## 🔧 문제 해결 (Troubleshooting)

### k6 실행 오류

**문제: `k6: command not found`**
```bash
# 해결: k6 설치
brew install k6  # macOS
# 또는
choco install k6  # Windows
# 또는 공식 문서 참조: https://k6.io/docs/get-started/installation/
```

**문제: `ECONNREFUSED localhost:8000`**
```bash
# 해결: 서비스 상태 확인
cd ..
docker-compose ps

# 서비스 재시작
docker-compose restart auth-service
docker-compose restart litellm-proxy

# 로그 확인
docker-compose logs -f auth-service
```

### 성능 미달

**문제: TPS가 목표에 미달 (예: 250 TPS instead of 350)**

**원인 1: 리소스 부족**
```bash
# CPU/메모리 사용률 확인
docker stats

# 해결: docker-compose.yml에서 리소스 증설
services:
  litellm-proxy:
    deploy:
      resources:
        limits:
          cpus: '2.0'
          memory: 4G
```

**원인 2: DB 커넥션 풀 부족**
```bash
# 해결: PostgreSQL 커넥션 설정 확인
# .env 파일에서
DATABASE_POOL_SIZE=100
DATABASE_MAX_OVERFLOW=50
```

**원인 3: Redis 커넥션 부족**
```bash
# 해결: config.js에서 Redis pool 설정
REDIS_MAX_CONNECTIONS=600
```

**원인 4: LLM API Rate Limit**
```bash
# 확인: 로그에서 429 에러 확인
docker-compose logs litellm-proxy | grep "429"

# 해결:
# - API 키 로테이션 설정
# - Rate limit 증설 요청
# - 테스트 시 더 적은 사용자로 조정
```

### 에러율 높음

**문제: 에러율 > 0.1% (운영 기준 초과)**

**에러 유형별 대응:**
```bash
# 1. 401 Unauthorized
# → JWT 토큰 생성/검증 문제
docker-compose logs auth-service | grep "401"

# 2. 500 Internal Server Error
# → 백엔드 로직 오류
docker-compose logs litellm-proxy | grep "500"

# 3. 502 Bad Gateway
# → LLM API 연결 문제
# LLM API 키 및 엔드포인트 확인

# 4. 504 Gateway Timeout
# → LLM 응답 지연
# Timeout 설정 증가 또는 모델 변경
```

### 시각화 스택 문제

**문제: InfluxDB 연결 실패**
```bash
# 확인
docker-compose ps influxdb
curl http://localhost:8086/health

# 해결
cd performance-test
docker-compose down
docker-compose up -d influxdb
docker-compose logs influxdb
```

**문제: Grafana에서 데이터 안 보임**
```bash
# 1. Data Source 설정 확인
# URL: http://influxdb:8086 (컨테이너 이름 사용)
# Token: k6-admin-token
# Organization: k6
# Bucket: k6

# 2. k6 실행 시 --out 옵션 확인
k6 run --out influxdb=http://localhost:8086/k6 k6/scenario-test.js
```

### 일반적인 질문

**Q: 테스트 중간에 중단하려면?**
```bash
# Ctrl+C로 중단
# 부분 결과는 저장되지 않음 (k6 특성)
```

**Q: 더 낮은 부하로 테스트하려면?**
```bash
# config.js 수정 또는 직접 k6 스크립트 수정
# 예: scenario-test.js의 TOTAL_USERS 값 변경
const TOTAL_USERS = 1000;  // 3000 → 1000으로 감소
```

**Q: 특정 LLM 모델만 테스트하려면?**
```bash
# k6 스크립트에서 TEST_MODELS 수정
const MODELS = ['claude-3-haiku-20240307'];  // 1개 모델만
```

**Q: Think time을 조정하려면?**
```bash
# config.js에서 조정
WORKLOAD = {
  think_time_min: 5,    // 3 → 5초
  think_time_max: 10,   // 8 → 10초
  think_time_avg: 7,    // 6 → 7초
}
```

## 📝 다음 단계

1. **초기 검증**: `./run-tests.sh smoke` (1분)
2. **운영 검증**: `./run-tests.sh scenario` (10분, 350 TPS) ⭐
3. **극한 검증**: `./run-tests.sh stress` (15분, 800 TPS - 전원 Burst)
4. **배포 전**: `./run-tests.sh soak` (24시간, 350 TPS)
