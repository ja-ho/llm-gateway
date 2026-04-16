# Model Management Guide

LLM Gateway의 모델 관리 시스템 가이드입니다.

## 📊 아키텍처

```
┌─────────────────────────────────────┐
│  llm_models (PostgreSQL)            │  ← Source of Truth
│  - provider, is_active, cost        │
│  - Fast queries, custom fields      │
└────────────┬────────────────────────┘
             │
             │ PostgreSQL NOTIFY
             ▼
┌─────────────────────────────────────┐
│  config/auto_sync_models.py         │  ← Auto-rebuild listener
│  - Listens to DB changes            │
│  - Rebuilds config.yaml              │
│  - Restarts LiteLLM                  │
└────────────┬────────────────────────┘
             │
             ▼
┌─────────────────────────────────────┐
│  config.yaml                         │  ← LiteLLM configuration
│  (auto-generated)                    │
└────────────┬────────────────────────┘
             │
             │ LiteLLM reads on startup
             ▼
┌─────────────────────────────────────┐
│  LiteLLM Proxy                       │  ← Serves requests
└─────────────────────────────────────┘
```

## 🚀 Quick Start

### 1. 모델 추가 (Admin UI)

```
http://localhost:8001/admin/models
```

1. "Add New Model" 폼 작성
2. Submit 클릭
3. `llm_models` 테이블에 자동 INSERT
4. PostgreSQL NOTIFY 발생

### 2. 자동 Config 재생성 (선택)

**방법 A: 자동 Sync 스크립트 실행**

```bash
# Terminal 1: Auto-sync 데몬 실행
python config/auto_sync_models.py

# 이제 DB 변경 시 자동으로:
# 1. config.yaml 재생성
# 2. LiteLLM 재시작
```

**방법 B: 수동 실행**

```bash
# Config 재생성
python config/build_config_from_db.py

# LiteLLM 재시작
docker restart llm-gateway-litellm
```

## 📋 llm_models 테이블 스키마

```sql
CREATE TABLE llm_models (
    id SERIAL PRIMARY KEY,
    model_name VARCHAR(100) UNIQUE,      -- 'gpt-4o', 'claude-3-5-sonnet-20241022'
    provider VARCHAR(50),                 -- 'openai', 'anthropic', 'ollama'
    litellm_model VARCHAR(100),          -- 'openai/gpt-4o', 'anthropic/claude-3-5-sonnet'

    -- API 설정
    api_base TEXT,                       -- 커스텀 엔드포인트 (optional)
    api_key_env VARCHAR(50),             -- 'OPENAI_API_KEY' (환경 변수 이름)
    api_key_required BOOLEAN,            -- API 키 필요 여부

    -- 모델 스펙
    max_tokens INT,                      -- 128000
    max_output_tokens INT,               -- 16384

    -- 비용 (per token)
    input_cost_per_token DECIMAL(12,10), -- 0.000003 = $3/1M tokens
    output_cost_per_token DECIMAL(12,10),

    -- 기능 지원
    supports_function_calling BOOLEAN,
    supports_vision BOOLEAN,
    supports_streaming BOOLEAN,

    -- 상태
    is_active BOOLEAN,                   -- FALSE면 config.yaml에서 제외

    -- 메타데이터
    description TEXT,
    tags JSONB,

    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ
);
```

## 🔄 Workflow

### Current Implementation (AS-IS)

```bash
# 1. 모델 추가/수정
INSERT INTO llm_models (...) VALUES (...);

# 2. PostgreSQL NOTIFY 발생
-- Trigger: notify_llm_models_change()

# 3a. Auto-sync 실행 중이면 (권장)
#     → auto_sync_models.py가 자동 처리
#     → config.yaml 재생성 + LiteLLM 재시작

# 3b. 수동 실행
python config/build_config_from_db.py
docker restart llm-gateway-litellm

# 4. LiteLLM이 새 config.yaml 읽음
# 5. 새 모델 사용 가능!
```

### Future Implementation (TO-BE)

**LiteLLM Prisma DB 연동 후 (PoC 필요)**:

```bash
# 1. 모델 추가/수정
INSERT INTO llm_models (...) VALUES (...);

# 2. Trigger auto-sync
-- llm_models → LiteLLM_ProxyModelTable

# 3. LiteLLM 자동 감지 (store_model_in_db: true)
# 4. 즉시 사용 가능 (재시작 불필요!)
```

See: `migrations/TOBE_litellm_prisma_sync.sql`

## 📝 사용 예시

### 모델 추가

```sql
INSERT INTO llm_models (
    model_name, provider, litellm_model,
    api_key_env, max_tokens,
    input_cost_per_token, output_cost_per_token,
    supports_function_calling, is_active,
    description
) VALUES (
    'gpt-4-turbo',
    'openai',
    'openai/gpt-4-turbo-preview',
    'OPENAI_API_KEY',
    128000,
    0.00001,
    0.00003,
    TRUE,
    TRUE,
    'GPT-4 Turbo with 128K context'
);
```

### 모델 비활성화

```sql
-- config.yaml에서 즉시 제외됨
UPDATE llm_models
SET is_active = FALSE
WHERE model_name = 'gpt-4-turbo';
```

### 모델 목록 조회

```sql
-- 활성화된 모델만
SELECT model_name, provider, input_cost_per_token, is_active
FROM llm_models
WHERE is_active = TRUE
ORDER BY provider, model_name;

-- Provider별 통계
SELECT
    provider,
    COUNT(*) as model_count,
    AVG(input_cost_per_token) as avg_input_cost
FROM llm_models
WHERE is_active = TRUE
GROUP BY provider;
```

## 🛠️ Troubleshooting

### 문제: 모델을 추가했는데 LiteLLM에서 안 보임

```bash
# 1. llm_models 확인
psql -U postgres -d llm_gateway -c "SELECT model_name, is_active FROM llm_models WHERE model_name = 'YOUR_MODEL';"

# 2. config.yaml 확인
grep -A 5 "YOUR_MODEL" config.yaml

# 3. config.yaml 수동 재생성
python config/build_config_from_db.py

# 4. LiteLLM 재시작
docker restart llm-gateway-litellm

# 5. LiteLLM 로그 확인
docker logs llm-gateway-litellm | tail -50
```

### 문제: auto_sync_models.py가 작동 안 함

```bash
# PostgreSQL NOTIFY 테스트
psql -U postgres -d llm_gateway

# Terminal 1
LISTEN llm_models_changed;

# Terminal 2
INSERT INTO llm_models (...) VALUES (...);

# Terminal 1에서 notification 확인
# Asynchronous notification "llm_models_changed" with payload "..." received from server process
```

### 문제: API 키 에러

```bash
# .env에 API 키 확인
grep "OPENAI_API_KEY" .env.dev

# llm_models 테이블에서 api_key_env 확인
SELECT model_name, api_key_env, api_key_required
FROM llm_models
WHERE model_name = 'YOUR_MODEL';

# LiteLLM 환경 변수 확인
docker exec llm-gateway-litellm env | grep API_KEY
```

## 🔒 Best Practices

### 1. 프로덕션 배포 전 테스트

```bash
# 개발 환경에서 먼저 테스트
INSERT INTO llm_models (...) VALUES (...);
python config/build_config_from_db.py

# config.yaml 검증
litellm --config config.yaml --test
```

### 2. 비용 관리

```sql
-- 고비용 모델은 기본적으로 비활성화
UPDATE llm_models
SET is_active = FALSE
WHERE input_cost_per_token > 0.00001;  -- $10/1M tokens 이상

-- 필요할 때만 활성화
UPDATE llm_models
SET is_active = TRUE
WHERE model_name = 'claude-3-opus-20240229';
```

### 3. 모델 정보 최신 유지

```sql
-- 정기적으로 비용 정보 업데이트 (프로바이더 가격 변경 시)
UPDATE llm_models
SET
    input_cost_per_token = 0.000003,
    output_cost_per_token = 0.000015,
    updated_at = CURRENT_TIMESTAMP
WHERE model_name = 'claude-3-5-sonnet-20241022';
```

### 4. 모니터링

```sql
-- 사용 중인 모델 확인
SELECT
    m.model_name,
    m.provider,
    COUNT(l.*) as request_count,
    SUM(l.total_tokens) as total_tokens
FROM token_usage_logs l
JOIN llm_models m ON l.executed_model = m.model_name
WHERE l.created_at > NOW() - INTERVAL '24 hours'
GROUP BY m.model_name, m.provider
ORDER BY request_count DESC;
```

## 📚 관련 파일

- `init_db.sql` - llm_models 테이블 정의
- `config/build_config_from_db.py` - DB → config.yaml 변환
- `config/auto_sync_models.py` - PostgreSQL NOTIFY 리스너
- `auth_service/routers/models_admin.py` - Admin UI
- `migrations/TOBE_litellm_prisma_sync.sql` - 향후 계획 (Prisma 연동)

## 🚧 Roadmap

### Current (Implemented) ✅
- llm_models 테이블
- build_config_from_db.py
- PostgreSQL NOTIFY 트리거
- auto_sync_models.py (자동 재생성)
- Admin UI (models_admin.py)

### Future (Planned) 🔮
- LiteLLM Prisma DB 연동 (PoC 필요)
- Zero-downtime model updates
- Real-time model usage analytics
- Cost optimization recommendations
- Model A/B testing support

---

**Questions?** Check `migrations/TOBE_litellm_prisma_sync.sql` for future plans.
