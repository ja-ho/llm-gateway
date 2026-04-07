# Agent-Based Policy Use Cases

**작성일**: 2026-04-07
**목적**: Agent별 Over-Limit 정책 차별화 (UC 1.2, UC 1.5)

---

## 개요

LLM Gateway는 **Agent 단위로 사용량 초과 정책**을 차별화하여 적용합니다.

### Agent 유형

| Agent 유형 | 사용 모델 | Over-Limit 정책 | 사유 |
|-----------|---------|-----------------|------|
| **external_model_agent** | 외부 유료 API (Bedrock, OpenAI) | **BLOCK** (즉시 차단) | 종량제 비용 통제 필수 |
| **internal_model_agent** | 자체 호스팅 (vLLM, Ollama) | **FALLBACK** (경량 모델 전환) | 서비스 연속성 보장, 비용 고정 |

---

## UC 1.2: 외부 모델 Agent - 한도 초과 시 즉시 차단

### 📋 Use Case 정의

| 항목 | 내용 |
|------|------|
| **Use Case ID** | UC 1.2 |
| **Use Case Name** | External Model Agent - Limit Exceeded (BLOCK) |
| **대상** | `external_model_agent` (Bedrock, OpenAI 등 외부 유료 모델 사용) |
| **목적** | 외부 API 비용 폭증 방지 |
| **정책** | `over_limit_action = 'BLOCK'` |

### 🎯 시나리오

**배경:**
- Agent: `customer-support-chatbot` (고객 지원 챗봇)
- 모델: Anthropic Claude Opus 4 (외부 API, 고비용)
- 일일 한도: 1,000,000 tokens
- 정책: `external_model_block` (BLOCK)

**플로우:**

```
1. [09:00] customer-support-chatbot이 API 요청 시작
   ├─ 요청 모델: claude-opus-4
   ├─ 현재 사용량: 950,000 tokens
   ├─ 일일 한도: 1,000,000 tokens
   └─ ✅ 허용 (50,000 tokens 남음)

2. [10:30] 대량 요청으로 한도 초과
   ├─ 요청 모델: claude-opus-4
   ├─ 현재 사용량: 1,000,010 tokens
   ├─ 일일 한도: 1,000,000 tokens
   └─ ❌ 429 Too Many Requests (즉시 차단)

3. [다음 날 00:00 UTC] 카운터 리셋
   └─ ✅ 서비스 재개
```

### 💻 코드 경로

#### 1. DB 스키마 (`init_db.sql:161-166`)

```sql
-- Agent 생성 (external_model_agent)
INSERT INTO agents (id, agent_name, agent_type, policy_id)
VALUES (
    'a1111111-e89b-12d3-a456-426614174000'::UUID,
    'customer-support-chatbot',
    'external_model_agent',
    1  -- external_model_block policy
);

-- Policy 정의
INSERT INTO usage_policies (policy_name, daily_token_limit, over_limit_action)
VALUES ('external_model_block', 1000000, 'BLOCK');
```

#### 2. Policy 조회 (`database_v2.py:123-172`)

```python
async def get_user_policy(self, user_id: str) -> Dict[str, Any]:
    """
    Agent의 policy를 우선 반환 (Policy Resolution Priority)
    """
    row = await conn.fetchrow(
        """
        SELECT
            COALESCE(agent_p.daily_token_limit, user_p.daily_token_limit, 0),
            COALESCE(agent_p.over_limit_action, user_p.over_limit_action, 'BLOCK'),
            a.agent_type
        FROM users u
        LEFT JOIN agents a ON u.agent_id = a.id
        LEFT JOIN usage_policies agent_p ON a.policy_id = agent_p.id
        WHERE u.id = $1
        """,
        user_id
    )
    # Returns: daily_token_limit=1000000, over_limit_action='BLOCK', agent_type='external_model_agent'
```

#### 3. 한도 초과 처리 (`custom_callback_v2_enhanced.py:132-144`)

```python
if daily_limit > 0 and current_usage >= daily_limit:
    logger.warning(
        f"Daily limit exceeded: user={user_id}, "
        f"usage={current_usage}, limit={daily_limit}, mode={mode}"
    )

    # Handle based on mode
    if mode == "BLOCK":
        # Hard block (429) - UC 1.2
        raise HTTPException(
            status_code=429,
            detail=f"Daily token limit exceeded. Used: {current_usage:,}, Limit: {daily_limit:,}. Resets at midnight UTC."
        )
```

### 📊 API 사용 예시

```bash
# 1. Agent 목록 조회
curl -X GET "http://localhost:8000/admin/agents" \
  -H "Cookie: session_id=..."

# Response:
{
  "agents": [
    {
      "agent_id": "a1111111-e89b-12d3-a456-426614174000",
      "agent_name": "customer-support-chatbot",
      "agent_type": "external_model_agent",
      "policy_name": "external_model_block",
      "daily_token_limit": 1000000,
      "over_limit_action": "BLOCK"
    }
  ]
}

# 2. LLM 요청 (한도 초과 시)
curl -X POST "http://localhost:4000/v1/chat/completions" \
  -H "Authorization: Bearer sk-customer-chatbot-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-opus-4",
    "messages": [{"role": "user", "content": "Hello"}]
  }'

# Response (429):
{
  "error": {
    "message": "Daily token limit exceeded. Used: 1,000,010, Limit: 1,000,000. Resets at midnight UTC.",
    "type": "rate_limit_exceeded",
    "code": 429
  }
}
```

### ✅ 검증 결과

| 항목 | 결과 |
|------|------|
| **Agent별 정책 분리** | ✅ agents 테이블로 관리 |
| **BLOCK 정책 작동** | ✅ 429 에러 반환 확인 |
| **로깅** | ✅ agent_id, agent_type 포함 |
| **캐시 무효화** | ✅ Policy 변경 시 즉시 적용 |

---

## UC 1.5: 내부 모델 Agent - 한도 초과 시 경량 모델 전환

### 📋 Use Case 정의

| 항목 | 내용 |
|------|------|
| **Use Case ID** | UC 1.5 |
| **Use Case Name** | Internal Model Agent - Limit Exceeded (FALLBACK) |
| **대상** | `internal_model_agent` (vLLM, Ollama 등 자체 호스팅 모델) |
| **목적** | 서비스 연속성 보장 (비용은 고정비) |
| **정책** | `over_limit_action = 'FALLBACK'`, `fallback_model = 'llama-3-8b'` |

### 🎯 시나리오

**배경:**
- Agent: `slack-bot` (사내 Slack 봇)
- 모델: llama-3-70b (자체 호스팅, 고성능)
- 일일 한도: 6,000,000 tokens
- 정책: `internal_model_fallback` (FALLBACK → llama-3-8b)

**플로우:**

```
1. [09:00] Slack Bot이 정상 요청
   ├─ 요청 모델: llama-3-70b (70B 파라미터 고성능 모델)
   ├─ 현재 사용량: 5,500,000 tokens
   ├─ 일일 한도: 6,000,000 tokens
   └─ ✅ llama-3-70b로 응답

2. [14:00] 한도 초과 (서비스 지속)
   ├─ 요청 모델: llama-3-70b
   ├─ 현재 사용량: 6,000,100 tokens
   ├─ 일일 한도: 6,000,000 tokens
   ├─ ⚠️ Fallback 적용
   └─ ✅ llama-3-8b로 자동 전환 (서비스 계속)
       ├─ metadata._fallback_applied = true
       ├─ metadata._original_model = "llama-3-70b"
       └─ executed_model = "llama-3-8b"

3. [다음 날 00:00 UTC] 카운터 리셋
   └─ ✅ llama-3-70b로 복귀
```

### 💻 코드 경로

#### 1. DB 스키마 (`init_db.sql:168-174`)

```sql
-- Agent 생성 (internal_model_agent)
INSERT INTO agents (id, agent_name, agent_type, policy_id)
VALUES (
    'a2222222-e89b-12d3-a456-426614174000'::UUID,
    'slack-bot',
    'internal_model_agent',
    2  -- internal_model_fallback policy
);

-- Policy 정의
INSERT INTO usage_policies (
    policy_name,
    daily_token_limit,
    over_limit_action,
    fallback_model
)
VALUES (
    'internal_model_fallback',
    6000000,
    'FALLBACK',
    'llama-3-8b'  -- 경량 모델로 전환
);
```

#### 2. Fallback 처리 (`custom_callback_v2_enhanced.py:146-156`)

```python
elif mode == "FALLBACK" and fallback_model:
    # Switch to fallback model - UC 1.5
    original_model = data.get("model", "")
    data["model"] = fallback_model  # llama-3-70b → llama-3-8b

    logger.info(
        f"Switching to fallback model: {original_model} → {fallback_model} "
        f"(user={user_id}, usage={current_usage}/{daily_limit})"
    )

    # Metadata에 기록
    data["metadata"]["_fallback_applied"] = True
    data["metadata"]["_original_model"] = original_model
```

#### 3. 로깅 (`custom_callback_v2_enhanced.py:564-585`)

```python
log_entry = {
    "timestamp": "2026-04-07T14:05:23.123Z",
    "event_type": "llm_usage",
    "user_id": "323e4567-e89b-12d3-a456-426614174000",
    "model": "llama-3-8b",  # 실제 사용된 모델
    "tokens": {"prompt": 120, "completion": 450, "total": 570},
    "latency_ms": 1234,
    "metadata": {
        "agent_id": "a2222222-e89b-12d3-a456-426614174000",
        "agent_name": "slack-bot",
        "agent_type": "internal_model_agent",
        "policy_mode": "FALLBACK",
        "fallback_applied": true,  # ✅ Fallback 적용됨
        "original_model": "llama-3-70b",  # 원래 요청한 모델
        "usage_before": 6000100,
        "daily_limit": 6000000
    }
}
```

### 📊 API 사용 예시

```bash
# 1. Agent Policy 조회
curl -X GET "http://localhost:8000/admin/agents/a2222222-e89b-12d3-a456-426614174000" \
  -H "Cookie: session_id=..."

# Response:
{
  "agent_id": "a2222222-e89b-12d3-a456-426614174000",
  "agent_name": "slack-bot",
  "agent_type": "internal_model_agent",
  "policy_id": 2,
  "is_active": true
}

# 2. LLM 요청 (한도 초과 시 Fallback)
curl -X POST "http://localhost:4000/v1/chat/completions" \
  -H "Authorization: Bearer sk-slack-bot-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "llama-3-70b",
    "messages": [{"role": "user", "content": "Summarize this document"}]
  }'

# Response (200 OK - Fallback 적용):
{
  "id": "chatcmpl-abc123",
  "model": "llama-3-8b",  # ✅ Fallback 모델로 응답
  "choices": [{
    "message": {
      "role": "assistant",
      "content": "Here's the summary..."
    },
    "finish_reason": "stop"
  }],
  "usage": {
    "prompt_tokens": 120,
    "completion_tokens": 450,
    "total_tokens": 570
  }
}

# 3. Kibana에서 Fallback 모니터링
GET /litellm-logs/_search
{
  "query": {
    "bool": {
      "must": [
        {"term": {"metadata.agent_name": "slack-bot"}},
        {"term": {"metadata.fallback_applied": true}}
      ]
    }
  }
}

# Response: Fallback 적용된 요청 목록 반환
```

### 📈 성능 비교

| 모델 | 파라미터 | 지연 시간 | 토큰/초 | 품질 |
|------|---------|---------|---------|------|
| **llama-3-70b** (원래) | 70B | ~3초 | ~50 tok/s | ⭐⭐⭐⭐⭐ |
| **llama-3-8b** (Fallback) | 8B | ~800ms | ~200 tok/s | ⭐⭐⭐ |

**트레이드오프:**
- ✅ 서비스 중단 방지 (가용성 100%)
- ⚠️ 응답 품질 약간 저하 (하지만 서비스는 계속)
- ✅ 비용 영향 없음 (자체 호스팅)

### ✅ 검증 결과

| 항목 | 결과 |
|------|------|
| **Agent별 정책 분리** | ✅ `internal_model_agent` 타입 구분 |
| **FALLBACK 정책 작동** | ✅ llama-3-70b → llama-3-8b 전환 확인 |
| **메타데이터 기록** | ✅ `_fallback_applied`, `_original_model` 로깅 |
| **서비스 연속성** | ✅ 429 에러 없이 계속 응답 |
| **로그 분석** | ✅ Elasticsearch에서 Fallback 추적 가능 |

---

## 비교 요약

| 구분 | UC 1.2: External Model Agent | UC 1.5: Internal Model Agent |
|------|----------------------------|----------------------------|
| **Agent 예시** | `customer-support-chatbot` | `slack-bot` |
| **모델** | Claude Opus (Bedrock) | llama-3-70b (vLLM) |
| **일일 한도** | 1M tokens | 6M tokens |
| **Over-Limit 정책** | `BLOCK` | `FALLBACK` |
| **한도 초과 시** | ❌ 429 에러 (즉시 차단) | ✅ 경량 모델로 전환 |
| **Fallback 모델** | N/A | `llama-3-8b` |
| **비용 영향** | 🔴 종량제 (비용 폭증 위험) | 🟢 고정비 (영향 없음) |
| **서비스 연속성** | ❌ 중단 | ✅ 지속 |
| **사용 목적** | 고객 대면, 품질 우선 | 내부 도구, 가용성 우선 |

---

## Admin API 관리

### Agent 생성

```bash
# UC 1.2: External Model Agent 생성
curl -X POST "http://localhost:8000/admin/agents" \
  -H "Cookie: session_id=..." \
  -F "agent_name=data-analysis-agent" \
  -F "agent_type=external_model_agent" \
  -F "description=Claude Opus for complex data analysis" \
  -F "policy_id=1"  # external_model_block

# UC 1.5: Internal Model Agent 생성
curl -X POST "http://localhost:8000/admin/agents" \
  -H "Cookie: session_id=..." \
  -F "agent_name=recommendation-engine" \
  -F "agent_type=internal_model_agent" \
  -F "description=Product recommendation using vLLM" \
  -F "policy_id=2"  # internal_model_fallback
```

### Agent Policy 변경

```bash
# External → Internal 정책으로 변경 (BLOCK → FALLBACK)
curl -X PUT "http://localhost:8000/admin/agents/a1111111-e89b-12d3-a456-426614174000/policy" \
  -H "Cookie: session_id=..." \
  -F "policy_id=2"

# Response:
{
  "message": "✅ Agent policy updated successfully",
  "details": {
    "agent_id": "a1111111-e89b-12d3-a456-426614174000",
    "new_policy_id": 2,
    "cache_invalidated": 145,
    "note": "New policy applies immediately on next request"
  }
}
```

### Agent Kill Switch

```bash
# Agent 전체 차단 (모든 하위 사용자 차단)
curl -X POST "http://localhost:8000/admin/agents/a2222222-e89b-12d3-a456-426614174000/block" \
  -H "Cookie: session_id=..." \
  -F "reason=Security incident - suspicious activity detected"

# Response:
{
  "message": "✅ Agent a2222222-e89b-12d3-a456-426614174000 blocked successfully",
  "details": {
    "agent_id": "a2222222-e89b-12d3-a456-426614174000",
    "reason": "Security incident - suspicious activity detected",
    "blocked_by": "admin_user_id",
    "policy_cache_invalidated": 145,
    "auth_cache_invalidated": 23,
    "note": "All users under this agent will be denied access on next authentication"
  }
}
```

---

## 결론

✅ **UC 1.2 (External Model - BLOCK)**: 외부 유료 API 비용 통제 완벽히 작동
✅ **UC 1.5 (Internal Model - FALLBACK)**: 자체 호스팅 모델의 서비스 연속성 보장

**핵심 이점:**
1. **비용 최적화**: 외부 API는 엄격히 차단, 내부 모델은 유연하게 운영
2. **서비스 가용성**: 내부 Agent는 Fallback으로 중단 없는 서비스
3. **운영 유연성**: Agent별 정책을 독립적으로 변경 가능
4. **모니터링**: Elasticsearch/Kibana로 Fallback 패턴 분석
