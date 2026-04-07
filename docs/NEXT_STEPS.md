# 다음 단계 제안

**작성일**: 2026-04-07
**현재 상태**: ✅ 11/11 유즈 케이스 완벽 지원
**배포 준비도**: 🟡 85% (프로덕션 배포 전 몇 가지 설정 필요)

---

## 📌 우선순위별 작업 계획

### 🔴 P0: 프로덕션 배포 전 필수 작업

#### 1. SSO Service 및 JWT 키 설정

**현재 상태**: SSO Service와 Proxy 분리 완료, JWT 키 생성 필요

**필요 작업**:

**Step 1: JWT 키쌍 생성 (RS256)**
```bash
# 자동 생성 스크립트 사용
./scripts/generate_jwt_keys.sh

# 생성 파일:
# - keys/jwt-private.pem (SSO Service 전용, 절대 공유 금지!)
# - keys/jwt-public.pem
# - keys/jwks.json (Proxy가 사용)

# 프로덕션: Secret Manager로 이동
aws secretsmanager create-secret \
  --name prod/llm-gateway/jwt-private-key \
  --secret-string file://keys/jwt-private.pem
```

**Step 2: SSO Service 환경 변수** (auth_service - Port 8000)
```bash
# JWT 서명 (자체 발급)
JWT_PRIVATE_KEY_PATH=/secure/path/jwt-private.pem
JWT_JWKS_FILE_PATH=/app/keys/jwks.json
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy

# Database (사용자 프로비저닝)
POSTGRES_HOST=prod-db.company.com
POSTGRES_DB=llm_gateway
POSTGRES_USER=sso_service
POSTGRES_PASSWORD=${DB_PASSWORD}

# Redis (Session)
REDIS_URL=redis://prod-redis.company.com:6379/0

# 외부 SSO 연동 (Optional - Keycloak, Okta 등)
SSO_AUTHORIZE_URL=https://idp.company.com/oauth2/authorize
SSO_TOKEN_URL=https://idp.company.com/oauth2/token
SSO_USERINFO_URL=https://idp.company.com/oauth2/userinfo
SSO_CLIENT_ID=llm-gateway-prod
SSO_CLIENT_SECRET=${SSO_SECRET}
SSO_REDIRECT_URI=https://sso.company.com/auth/callback

# Session
SESSION_SECRET=$(openssl rand -base64 32)
```

**Step 3: LLM Proxy 환경 변수** (litellm - Port 4000)
```bash
# JWT 검증 (SSO Service의 JWKS)
JWT_JWKS_URL=https://sso.company.com/.well-known/jwks.json
JWT_ISSUER=llm-gateway-sso
JWT_AUDIENCE=llm-gateway-proxy

# Database (팀 정책 조회 - fallback만)
POSTGRES_HOST=prod-db.company.com
POSTGRES_DB=llm_gateway
POSTGRES_USER=proxy_service
POSTGRES_PASSWORD=${DB_PASSWORD}

# Redis (정책 캐싱)
REDIS_URL=redis://prod-redis.company.com:6379/0

# LiteLLM
LITELLM_MASTER_KEY=$(openssl rand -base64 32)
```

**Step 4: JWKS 엔드포인트 확인**
```bash
# SSO Service가 JWKS 제공하는지 확인
curl https://sso.company.com/.well-known/jwks.json

# Response 예시:
# {
#   "keys": [{
#     "kty": "RSA",
#     "use": "sig",
#     "kid": "llm-gateway-2024",
#     "alg": "RS256",
#     "n": "xGOr...",
#     "e": "AQAB"
#   }]
# }
```

**예상 시간**: 2시간
**담당자**: DevOps + Security Team
**참조**: [SSO_SERVICE.md](./SSO_SERVICE.md) - 상세 설정 가이드

---

#### 2. 초기 Agent 및 Policy 설정

**현재 상태**: 샘플 데이터만 존재

**필요 작업**:
```sql
-- 1. 프로덕션 Policy 생성
INSERT INTO usage_policies (
    policy_name,
    daily_token_limit,
    monthly_token_limit,
    over_limit_action,
    fallback_model
) VALUES
    -- External Model용
    ('prod_external_strict', 500000, 15000000, 'BLOCK', NULL),
    ('prod_external_moderate', 1000000, 30000000, 'BLOCK', NULL),

    -- Internal Model용
    ('prod_internal_standard', 5000000, 150000000, 'FALLBACK', 'llama-3-8b'),
    ('prod_internal_premium', 10000000, 300000000, 'FALLBACK', 'llama-3-8b');

-- 2. 실제 Agent 등록
INSERT INTO agents (agent_name, agent_type, description, policy_id)
VALUES
    ('customer-chatbot', 'external_model_agent', 'Production customer support chatbot', 1),
    ('slack-assistant', 'internal_model_agent', 'Internal Slack assistant', 3),
    ('code-review-bot', 'internal_model_agent', 'Automated code review bot', 3);

-- 3. User API 키 생성
-- auth_service Web UI에서 진행
```

**예상 시간**: 2시간
**담당자**: Admin + Dev Lead

---

#### 3. Kibana 대시보드 초기 설정

**현재 상태**: Kibana 서비스만 실행 중, 대시보드 없음

**필요 작업**:

**Step 1: 인덱스 패턴 생성** (Kibana UI)
```
1. Kibana → Management → Index Patterns
2. Create Index Pattern: "litellm-logs-*"
3. Time field: @timestamp (또는 timestamp)
4. Save
```

**Step 2: 핵심 시각화 3개 생성**

1. **Agent별 요청 분포** (Pie Chart)
   - Metric: Count
   - Split slices: metadata.agent_name.keyword

2. **Fallback 발생률** (Line Chart)
   - Y-axis: Count where metadata.fallback_applied = true
   - X-axis: timestamp (1시간 간격)
   - Split series: metadata.agent_name.keyword

3. **일일 사용량 추이** (Area Chart)
   - Y-axis: Sum of tokens.total
   - X-axis: timestamp (1일 간격)
   - Split series: metadata.agent_type.keyword

**Step 3: 대시보드 생성**
```
Dashboard Name: "LLM Gateway - Agent Monitoring"
Visualizations:
  - Agent별 요청 분포
  - Fallback 발생률
  - 일일 사용량 추이
Auto-refresh: 30초
```

**예상 시간**: 3시간
**담당자**: Data Analyst + DevOps

---

#### 4. DB 백업 및 복구 절차 수립

**현재 상태**: PostgreSQL 백업 없음

**필요 작업**:
```bash
# 1. 자동 백업 크론 작성
cat > /etc/cron.d/llm-gateway-backup << 'EOF'
# Daily PostgreSQL backup at 3 AM
0 3 * * * postgres pg_dump llm_gateway | gzip > /backups/llm_gateway_$(date +\%Y\%m\%d).sql.gz

# Cleanup old backups (keep 30 days)
0 4 * * * find /backups -name "llm_gateway_*.sql.gz" -mtime +30 -delete
EOF

# 2. 복구 절차 문서화
cat > docs/DB_RECOVERY.md << 'EOF'
# 데이터베이스 복구 절차

## 1. 백업 목록 확인
ls -lh /backups/llm_gateway_*.sql.gz

## 2. 복구 실행
gunzip < /backups/llm_gateway_20260407.sql.gz | psql llm_gateway

## 3. 검증
psql llm_gateway -c "SELECT COUNT(*) FROM users;"
EOF
```

**예상 시간**: 2시간
**담당자**: DBA

---

### 🟡 P1: 운영 초기 필요 작업

#### 5. Slack 알림 연동 (Fallback 급증 시)

**목적**: Internal Agent의 Fallback 비율이 50% 초과 시 알림

**구현 방법** (Elasticsearch Watcher 사용):

```json
PUT _watcher/watch/fallback-alert
{
  "trigger": {
    "schedule": {"interval": "10m"}
  },
  "input": {
    "search": {
      "request": {
        "indices": ["litellm-logs-*"],
        "body": {
          "query": {
            "bool": {
              "must": [
                {"range": {"@timestamp": {"gte": "now-10m"}}},
                {"term": {"metadata.agent_type": "internal_model_agent"}}
              ]
            }
          },
          "aggs": {
            "fallback_rate": {
              "filters": {
                "filters": {
                  "total": {"match_all": {}},
                  "fallback": {"term": {"metadata.fallback_applied": true}}
                }
              },
              "aggs": {
                "rate": {
                  "bucket_script": {
                    "buckets_path": {
                      "fallback": "fallback._count",
                      "total": "total._count"
                    },
                    "script": "params.total > 0 ? (params.fallback / params.total) * 100 : 0"
                  }
                }
              }
            }
          }
        }
      }
    }
  },
  "condition": {
    "script": "ctx.payload.aggregations.fallback_rate.rate.value > 50"
  },
  "actions": {
    "slack_notification": {
      "webhook": {
        "url": "https://hooks.slack.com/services/YOUR/WEBHOOK/URL",
        "method": "POST",
        "body": """
{
  "text": "⚠️ Internal Agent Fallback Alert",
  "attachments": [{
    "color": "warning",
    "fields": [
      {"title": "Fallback Rate", "value": "{{ctx.payload.aggregations.fallback_rate.rate.value}}%", "short": true},
      {"title": "Time Range", "value": "Last 10 minutes", "short": true}
    ]
  }]
}
"""
      }
    }
  }
}
```

**대안** (간단한 Python 스크립트):
```python
# tools/fallback_monitor.py
import requests
from datetime import datetime, timedelta

def check_fallback_rate():
    # Elasticsearch 쿼리
    es_url = "http://elasticsearch:9200/litellm-logs-*/_search"
    query = {
        "query": {
            "bool": {
                "must": [
                    {"range": {"@timestamp": {"gte": "now-10m"}}},
                    {"term": {"metadata.agent_type": "internal_model_agent"}}
                ]
            }
        },
        "aggs": {
            "total": {"value_count": {"field": "_id"}},
            "fallback_count": {
                "filter": {"term": {"metadata.fallback_applied": True}}
            }
        }
    }

    resp = requests.post(es_url, json=query).json()
    total = resp["aggregations"]["total"]["value"]
    fallback = resp["aggregations"]["fallback_count"]["doc_count"]

    if total > 0:
        rate = (fallback / total) * 100
        if rate > 50:
            send_slack_alert(rate, total, fallback)

def send_slack_alert(rate, total, fallback):
    webhook_url = os.getenv("SLACK_WEBHOOK_URL")
    requests.post(webhook_url, json={
        "text": f"⚠️ Fallback rate: {rate:.1f}% ({fallback}/{total} requests)"
    })

if __name__ == "__main__":
    check_fallback_rate()
```

**크론 설정**:
```bash
*/10 * * * * python /app/tools/fallback_monitor.py
```

**예상 시간**: 4시간
**담당자**: DevOps + SRE

---

#### 6. Agent별 월간 비용 리포트 자동화

**목적**: 매월 1일에 지난달 Agent별 비용 리포트 생성

**구현**:

```python
# tools/monthly_cost_report.py
import psycopg2
from datetime import datetime, timedelta
import pandas as pd

def generate_monthly_report(year, month):
    conn = psycopg2.connect(
        host="postgres",
        database="llm_gateway",
        user="postgres",
        password=os.getenv("POSTGRES_PASSWORD")
    )

    # Agent별 사용량 조회
    query = """
    SELECT
        a.agent_name,
        a.agent_type,
        SUM(l.total_tokens) as total_tokens,
        SUM(CASE WHEN l.is_redirected THEN l.total_tokens ELSE 0 END) as fallback_tokens,
        COUNT(*) as request_count,
        l.requested_model
    FROM token_usage_logs l
    JOIN users u ON l.user_id = u.id
    JOIN agents a ON u.agent_id = a.id
    WHERE DATE_TRUNC('month', l.created_at) = %s
    GROUP BY a.agent_name, a.agent_type, l.requested_model
    ORDER BY total_tokens DESC
    """

    start_date = datetime(year, month, 1)
    df = pd.read_sql(query, conn, params=[start_date])

    # 모델별 가격 (예시)
    PRICING = {
        "claude-opus-4": {"input": 15, "output": 75},  # $/M tokens
        "claude-sonnet-4": {"input": 3, "output": 15},
        "llama-3-70b": {"input": 0, "output": 0},  # Internal (무료)
        "llama-3-8b": {"input": 0, "output": 0},
    }

    # 비용 계산
    df["estimated_cost"] = df.apply(
        lambda row: (row["total_tokens"] / 1_000_000) * PRICING.get(row["requested_model"], {}).get("input", 0),
        axis=1
    )

    # 리포트 생성
    report = f"""
    # LLM Gateway 월간 비용 리포트

    **기간**: {year}년 {month}월
    **생성일**: {datetime.now().isoformat()}

    ## Agent별 요약

    {df.to_markdown(index=False)}

    ## 총계
    - **Total Requests**: {df['request_count'].sum():,}
    - **Total Tokens**: {df['total_tokens'].sum():,}
    - **Fallback Tokens**: {df['fallback_tokens'].sum():,}
    - **Estimated Cost**: ${df['estimated_cost'].sum():.2f}
    """

    # 파일 저장
    filename = f"reports/cost_report_{year}{month:02d}.md"
    with open(filename, "w") as f:
        f.write(report)

    print(f"Report generated: {filename}")

    # Slack 전송 (선택)
    send_slack_report(report)

if __name__ == "__main__":
    now = datetime.now()
    last_month = now.replace(day=1) - timedelta(days=1)
    generate_monthly_report(last_month.year, last_month.month)
```

**크론 설정**:
```bash
# 매월 1일 오전 9시에 실행
0 9 1 * * python /app/tools/monthly_cost_report.py
```

**예상 시간**: 6시간
**담당자**: Data Engineer

---

### 🟢 P2: 시스템 성숙도 개선 작업

#### 7. 부하 테스트 및 성능 튜닝

**목적**: 800 TPS 목표 검증

**테스트 시나리오**:

```bash
# Locust를 사용한 부하 테스트
# locustfile.py
from locust import HttpUser, task, between

class LLMGatewayUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        # JWT 토큰 또는 API Key
        self.headers = {
            "Authorization": "Bearer sk-test-key",
            "Content-Type": "application/json"
        }

    @task(3)
    def chat_completion(self):
        payload = {
            "model": "llama-3-70b",
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 100
        }
        self.client.post(
            "/v1/chat/completions",
            json=payload,
            headers=self.headers
        )

    @task(1)
    def health_check(self):
        self.client.get("/health/liveliness")

# 실행
locust -f locustfile.py --host=http://localhost:4000 --users=1000 --spawn-rate=50
```

**성능 메트릭 수집**:
- Latency: p50, p95, p99
- Throughput: RPS
- Error rate: 4xx, 5xx
- Redis hit rate

**예상 시간**: 8시간
**담당자**: SRE + Performance Engineer

---

#### 8. 동적 Policy (시간대별 정책)

**목적**: 피크 시간에는 FALLBACK, 한가한 시간에는 고성능 모델 사용

**구현** (Redis에 시간대별 정책 저장):

```python
# custom_callback_v2_enhanced.py에 추가
async def _get_time_based_policy(self, agent_id: str, base_policy: Dict) -> Dict:
    """
    시간대별 동적 정책 적용

    예: 업무 시간(9-18시)에는 FALLBACK 강제, 그 외 시간은 원래 모델 허용
    """
    current_hour = datetime.now(timezone.utc).hour

    # Redis에서 시간대별 정책 조회
    schedule_key = f"policy:schedule:{agent_id}"
    schedule = await redis_manager.redis.get(schedule_key)

    if schedule:
        schedule_config = json.loads(schedule)
        for rule in schedule_config.get("rules", []):
            if rule["start_hour"] <= current_hour < rule["end_hour"]:
                # 시간대 정책 적용
                base_policy["mode"] = rule.get("mode", base_policy["mode"])
                base_policy["fallback_model"] = rule.get("fallback_model", base_policy["fallback_model"])
                logger.info(f"Time-based policy applied: {rule}")
                break

    return base_policy
```

**Admin API로 스케줄 설정**:
```bash
# 업무 시간(9-18시)에는 FALLBACK 강제
curl -X POST "http://localhost:8000/admin/agents/a2222222/schedule" \
  -H "Cookie: session_id=..." \
  -d '{
    "rules": [
      {
        "name": "Business Hours",
        "start_hour": 9,
        "end_hour": 18,
        "mode": "FALLBACK",
        "fallback_model": "llama-3-8b"
      },
      {
        "name": "Off Hours",
        "start_hour": 18,
        "end_hour": 9,
        "mode": "ALLOW",
        "fallback_model": null
      }
    ]
  }'
```

**예상 시간**: 12시간
**담당자**: Backend Engineer

---

## 📅 권장 실행 순서

```mermaid
gantt
    title 프로덕션 배포 로드맵
    dateFormat YYYY-MM-DD
    section P0 (필수)
    JWT 키 생성           :p0-1, 2026-04-08, 1d
    Agent 초기 설정       :p0-2, after p0-1, 1d
    Kibana 대시보드       :p0-3, after p0-2, 2d
    DB 백업 설정          :p0-4, after p0-1, 1d

    section P1 (중요)
    Slack 알림 연동       :p1-1, after p0-4, 2d
    비용 리포트 자동화    :p1-2, after p1-1, 2d

    section P2 (개선)
    부하 테스트           :p2-1, after p1-2, 3d
    동적 Policy 구현      :p2-2, after p2-1, 5d
```

**총 예상 기간**: 3주

---

## ✅ 체크리스트

### 배포 전 필수 확인

- [ ] JWT JWKS URL 설정 완료
- [ ] RSA 키쌍 생성 및 보안 저장소에 저장
- [ ] 프로덕션 Agent 및 Policy 등록
- [ ] Kibana 인덱스 패턴 및 대시보드 생성
- [ ] PostgreSQL 자동 백업 크론 작동 확인
- [ ] 복구 절차 1회 실전 테스트
- [ ] 모든 환경 변수 .env 파일에 설정
- [ ] Docker Compose health check 모두 통과
- [ ] 최소 3명의 Admin 계정 생성

### 배포 후 1주일 내

- [ ] Slack 알림 연동 및 테스트
- [ ] 월간 비용 리포트 첫 실행 (수동)
- [ ] Fallback 발생 패턴 모니터링
- [ ] Redis hit rate 90% 이상 확인
- [ ] Elasticsearch 디스크 사용량 확인

### 배포 후 1개월 내

- [ ] 부하 테스트 실행 (800 TPS 검증)
- [ ] 동적 Policy 필요 여부 검토
- [ ] Agent별 비용 분석 완료
- [ ] 사용자 피드백 수집 및 개선

---

## 💡 미래 개선 사항 (추후 검토)

### 로그 저장소 최적화 (Elasticsearch → ClickHouse)

**현재 상태**: Elasticsearch 사용 중
**제안**: ClickHouse로 마이그레이션

**예상 효과**:
- 💰 **비용 절감**: $1,239/월 (83% 절감)
- ⚡ **집계 성능**: 100배 빠른 월간 리포트 (10-60초 → 0.1-1초)
- 📦 **스토리지**: 90% 절감 (압축률 5-10배)
- 🚀 **쓰기 성능**: 10배 향상

**Trade-off**:
- ⚠️ Full-Text Search 미지원 (정형 쿼리로 대체)
- ⚠️ Grafana 설정 필요 (Kibana 대신)

**상세 문서**: [LOG_STORAGE_COMPARISON.md](./LOG_STORAGE_COMPARISON.md)

**검토 시기**:
- 트래픽이 2,000 TPS 이상으로 증가 시
- 스토리지 비용 부담 증가 시
- 월간 리포트 생성 시간이 병목이 될 때

**예상 작업 기간**: 4-5주
**ROI**: 3개월 내 회수

---

**최종 업데이트**: 2026-04-07
**담당**: DevOps Team + Platform Engineering
