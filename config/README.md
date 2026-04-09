# LLM Provider Configuration

프로바이더별로 분리된 모듈화 설정 시스템

## 📁 Directory Structure

```
config/
├── providers/              # 프로바이더별 모델 정의
│   ├── anthropic.yaml      # Claude models (5 models)
│   ├── openai.yaml         # GPT models (7 models)
│   ├── deepseek.yaml       # DeepSeek models (2 models)
│   ├── zhipu.yaml          # ChatGLM/GLM models (5 models)
│   ├── google.yaml         # Gemini models (4 models)
│   ├── alibaba.yaml        # Qwen models (5 models)
│   ├── baidu.yaml          # ERNIE models (4 models)
│   └── moonshot.yaml       # Kimi models (3 models)
├── enabled.yaml            # 활성화할 프로바이더 목록
├── litellm_settings.yaml   # LiteLLM 공통 설정
├── build_config.py         # config.yaml 생성 스크립트
├── README.md               # 이 파일
└── MIGRATION_PLAN.md       # DB 마이그레이션 계획

../config.yaml              # 자동 생성됨 (편집 금지!)
```

## 🚀 Quick Start

### 1. 프로바이더 활성화

```bash
# config/enabled.yaml 편집
providers:
  anthropic:
    enabled: true     # ✅ Claude models 활성화

  zhipu:
    enabled: true     # ✅ GLM models 활성화

  openai:
    enabled: false    # ❌ GPT models 비활성화
```

### 2. API 키 설정

```bash
# .env 또는 .env.dev에 API 키 추가
ANTHROPIC_API_KEY=sk-ant-...
ZHIPUAI_API_KEY=your-key-here

# API 키가 없으면 자동으로 해당 프로바이더는 스킵됩니다
```

### 3. Config 생성 및 상태 확인

**프로바이더 상태 확인:**
```bash
python config/build_config.py --status
```

**출력 예시:**
```
Provider Status
======================================================================

ACTIVE (2 providers, 12 models):
  OK anthropic            [ 5 models]  API: OK
  OK openai               [ 7 models]  API: OK

INACTIVE (6 providers):
  -- zhipu                [ 5 models]  Reason: Disabled in enabled.yaml
  -- google               [ 4 models]  Reason: API key not set
  -- alibaba              [ 5 models]  Reason: Disabled in enabled.yaml
  ...

======================================================================
Total: 8 providers configured

To activate a provider:
  1. Set API key in .env file
  2. Set enabled: true in config/enabled.yaml
  3. Run: python config/build_config.py
```

**Config 생성:**
```bash
python config/build_config.py
```

**출력 예시:**
```
LiteLLM Config Builder
==================================================
Building config from 2 enabled providers:
[OK] Loaded anthropic: 5 models
[OK] Loaded openai: 7 models

[SUCCESS] Config generated: config.yaml
          Total models: 12
[INFO] Updated status comments in config/enabled.yaml

==================================================
Skipped Providers (API keys not available):
  - zhipu: API key ZHIPUAI_API_KEY not available

To enable these providers:
  1. Set the required API keys in .env file
  2. Run: python config/build_config.py
==================================================
```

**자동 주석 업데이트:**

`build_config.py` 실행 시 `enabled.yaml`에 각 프로바이더 상태가 자동으로 주석으로 추가됩니다:

```yaml
providers:
  anthropic:
    enabled: true     # OK ACTIVE (5 models loaded)

  openai:
    enabled: true   # !! Skipped (API key not set)

  zhipu:
    enabled: false  # -- Available (5 models)
```

**주석 의미:**
- `# OK ACTIVE (N models loaded)` - 정상 작동 중
- `# !! Skipped (reason)` - 활성화되었으나 로드 실패 (API 키 없음 등)
- `# -- Available (N models)` - 비활성화 상태 (언제든지 활성화 가능)

### 4. 서비스 재시작

```bash
# Docker Compose 사용 시
docker-compose restart litellm

# 또는 전체 재시작
docker-compose down && docker-compose up -d
```

## 📝 Provider Config Format

각 프로바이더 YAML 파일은 다음 구조를 따릅니다:

```yaml
# config/providers/example.yaml

provider:
  name: example                    # 프로바이더 내부 ID
  display_name: "Example Provider" # 표시 이름
  api_key_env: EXAMPLE_API_KEY     # 환경 변수 이름
  description: "설명"

models:
  - model_name: example-model-1    # 사용자가 호출할 이름
    litellm_params:
      model: example/example-model-1  # LiteLLM 포맷
      api_key: os.environ/EXAMPLE_API_KEY

    model_info:
      max_tokens: 128000
      max_output_tokens: 4096
      input_cost_per_token: 0.000001
      output_cost_per_token: 0.000002
      supports_function_calling: true
      supports_vision: false
```

## 🔧 Common Tasks

### 프로바이더 상태 확인

언제든지 현재 활성화된 프로바이더와 비활성화된 프로바이더를 확인할 수 있습니다:

```bash
python config/build_config.py --status
```

이 명령어는:
- Config 파일을 생성하지 않고 상태만 확인
- 활성화된 프로바이더 (API 키 있음)
- 비활성화된 프로바이더 (enabled: false)
- API 키가 없어서 스킵된 프로바이더
- 각 프로바이더의 모델 개수

를 한눈에 보여줍니다.

또한 `config/enabled.yaml` 파일을 열어보면 각 프로바이더의 `enabled:` 줄 옆에 상태 주석이 자동으로 표시됩니다.

### 새 프로바이더 추가

1. **Provider config 생성**
   ```bash
   cp config/providers/anthropic.yaml config/providers/newprovider.yaml
   # 편집...
   ```

2. **enabled.yaml에 추가**
   ```yaml
   providers:
     newprovider:
       enabled: true
       config_file: providers/newprovider.yaml
       description: "New Provider"
   ```

3. **.env에 API 키 추가**
   ```bash
   NEWPROVIDER_API_KEY=your-key
   ```

4. **docker-compose에 환경 변수 추가**
   ```yaml
   # docker-compose.yml
   environment:
     - NEWPROVIDER_API_KEY=${NEWPROVIDER_API_KEY:-}
   ```

5. **Config 재생성**
   ```bash
   python config/build_config.py
   docker-compose restart litellm
   ```

### 모델 추가/제거

**기존 프로바이더에 새 모델 추가:**
```yaml
# config/providers/anthropic.yaml
models:
  - model_name: claude-new-model  # 추가
    litellm_params:
      model: anthropic/claude-new-model
      api_key: os.environ/ANTHROPIC_API_KEY
```

그 다음:
```bash
python config/build_config.py
docker-compose restart litellm
```

### 프로바이더 임시 비활성화

**enabled.yaml 편집:**
```yaml
providers:
  anthropic:
    enabled: false  # false로 변경
```

```bash
python config/build_config.py  # Config 재생성
docker-compose restart litellm  # 재시작
```

### OpenAI Compatible 프로바이더 추가

많은 LLM 프로바이더와 서버들이 OpenAI Compatible API를 제공합니다 (Ollama, vLLM, Together AI, LocalAI 등).

**방법 1: 템플릿 사용 (추천)**

1. **템플릿 복사:**
   ```bash
   cp config/providers/openai-compatible.yaml.template config/providers/ollama.yaml
   ```

2. **설정 수정:**
   ```yaml
   # config/providers/ollama.yaml
   provider:
     name: ollama
     display_name: "Ollama"
     api_key_env: OLLAMA_API_KEY   # 환경 변수 이름 (선택적)
     api_key_required: false        # 로컬 서버는 인증 불필요

   models:
     - model_name: llama3.1-8b
       litellm_params:
         model: openai/llama3.1:8b           # openai/ 프리픽스 필수
         api_base: http://localhost:11434/v1  # 커스텀 엔드포인트
         # api_key 생략 - 로컬 서버는 불필요
   ```

3. **핵심 파라미터:**
   - `model: openai/<model-name>` - openai/ 프리픽스 필수
   - `api_base` - 커스텀 API 엔드포인트
   - `api_key_required: false` - API 키 불필요 (로컬 서버 등)
   - `api_key` - 필요한 경우만 설정

**방법 2: 기존 예시 사용**

제공된 예시 파일을 복사해서 수정:
```bash
# Ollama (로컬 LLM)
cp config/providers/ollama.yaml config/providers/my-ollama.yaml

# vLLM (자체 호스팅)
cp config/providers/vllm.yaml config/providers/my-vllm.yaml

# Together AI
cp config/providers/together.yaml config/providers/my-together.yaml
```

**일반적인 OpenAI Compatible 엔드포인트:**

| 서비스 | api_base | 인증 |
|--------|----------|------|
| **Ollama** | `http://localhost:11434/v1` | 불필요 (로컬) |
| **vLLM** | `http://your-server:8000/v1` | 선택적 |
| **Together AI** | `https://api.together.xyz/v1` | 필수 |
| **Anyscale** | `https://api.endpoints.anyscale.com/v1` | 필수 |
| **LocalAI** | `http://localhost:8080/v1` | 불필요 (로컬) |
| **LM Studio** | `http://localhost:1234/v1` | 불필요 (로컬) |
| **Text Gen Inference** | `http://your-server/v1` | 선택적 |

**모델 이름 형식:**
```yaml
# Ollama
model: openai/llama3.1:8b

# vLLM (Hugging Face 모델명)
model: openai/meta-llama/Meta-Llama-3.1-8B-Instruct

# Together AI
model: openai/meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo
```

**활성화:**
```bash
# enabled.yaml에 추가
providers:
  ollama:
    enabled: true
    config_file: providers/ollama.yaml
    description: "Local Ollama models"

# Config 생성 및 재시작
python config/build_config.py
docker-compose restart litellm
```

## 🌍 Supported Providers

### Western Providers

| Provider | Models | Status | API Key Env |
|----------|--------|--------|-------------|
| **Anthropic** | Claude 3.5 Sonnet, Haiku (5) | ✅ Ready | `ANTHROPIC_API_KEY` |
| **OpenAI** | GPT-4o, o1-preview (7) | ✅ Ready | `OPENAI_API_KEY` |
| **DeepSeek** | Chat, Coder (2) | ✅ Ready | `DEEPSEEK_API_KEY` |
| **Google** | Gemini 1.5 Pro, Flash (4) | ✅ Ready | `GOOGLE_API_KEY` |

### Chinese Providers (中国大模型)

| Provider | Models | Status | API Key Env |
|----------|--------|--------|-------------|
| **Zhipu AI** | GLM-4, GLM-4-Air (5) | ✅ Ready | `ZHIPUAI_API_KEY` |
| **Alibaba** | Qwen-Max, Qwen-Plus (5) | ✅ Ready | `DASHSCOPE_API_KEY` |
| **Baidu** | ERNIE-Bot-4 (4) | ✅ Ready | `BAIDU_API_KEY` + `BAIDU_SECRET_KEY` |
| **Moonshot** | Kimi 8K/32K/128K (3) | ✅ Ready | `MOONSHOT_API_KEY` |

### OpenAI-Compatible Providers

| Provider | Type | Status | API Key Env |
|----------|------|--------|-------------|
| **Ollama** | Local server | ✅ Ready (example) | `OLLAMA_API_KEY` (optional) |
| **vLLM** | Self-hosted | ✅ Ready (example) | `VLLM_API_KEY` (optional) |
| **Together AI** | Cloud API | ✅ Ready (example) | `TOGETHER_API_KEY` |
| **Generic** | Any compatible | ✅ Template | `CUSTOM_API_KEY` |

**예시 파일 제공:**
- `config/providers/ollama.yaml` - Ollama 로컬 서버
- `config/providers/vllm.yaml` - vLLM 자체 호스팅
- `config/providers/together.yaml` - Together AI 클라우드
- `config/providers/openai-compatible.yaml.template` - 범용 템플릿

**지원 가능한 서비스:**
- LocalAI, LM Studio, Text Generation Inference
- Anyscale, Perplexity (Sonar API)
- 기타 모든 OpenAI-compatible 엔드포인트

## 🚨 Important Notes

### API Key Validation

- **API 키가 없으면 자동으로 스킵됩니다**
- Placeholder 값도 무효로 판단 (`XXXXX`, `your-key`, 등)
- 빈 문자열도 무효

### config.yaml 직접 편집 금지!

```yaml
# config.yaml (자동 생성됨)
# DO NOT EDIT MANUALLY - Changes will be overwritten
```

- `config.yaml`은 `build_config.py`로만 생성
- 직접 편집하면 다음 빌드 시 덮어쓰여짐
- 변경사항은 `config/providers/*.yaml` 또는 `config/enabled.yaml`에서

### Docker Volume Mount

```yaml
# docker-compose.yml
volumes:
  - ./config.yaml:/app/config.yaml:ro  # Read-only
```

- `config.yaml`은 read-only로 마운트
- 변경 후 컨테이너 재시작 필요

## 🐛 Troubleshooting

### 현재 상태가 궁금할 때

**가장 먼저 해야 할 일**:
```bash
python config/build_config.py --status
```

이 명령어로 모든 프로바이더의 상태를 한눈에 확인할 수 있습니다.

또는 `config/enabled.yaml` 파일을 열어보면 각 프로바이더 옆에 상태 주석이 표시됩니다:
```yaml
anthropic:
  enabled: true     # OK ACTIVE (5 models loaded)

openai:
  enabled: true   # !! Skipped (API key not set)

zhipu:
  enabled: false  # -- Available (5 models)
```

### "API key not set or invalid" 에러

**문제**: Provider가 스킵됨
```
[SKIP] openai: API key OPENAI_API_KEY not set or invalid
```

**해결**:
1. 상태 확인
   ```bash
   python config/build_config.py --status
   ```
2. `.env` 파일에서 API 키 확인
   ```bash
   cat .env | grep OPENAI_API_KEY
   ```
3. Placeholder 값이 아닌지 확인 (`XXXXX` 등)
4. 환경 변수로 export 되었는지 확인
   ```bash
   export OPENAI_API_KEY=sk-...
   ```
5. Config 재생성
   ```bash
   python config/build_config.py
   ```
6. 다시 상태 확인해서 `# OK ACTIVE` 주석이 붙었는지 확인

### "Config file not found" 경고

**문제**: Provider config 파일 없음
```
WARNING: Config file not found for zhipu: config/providers/zhipu.yaml
```

**해결**:
1. 파일 존재 확인
   ```bash
   ls config/providers/
   ```
2. `enabled.yaml`에서 `config_file` 경로 확인
3. 오타 수정

### LiteLLM이 모델을 인식하지 못함

**문제**: `ModelNotFoundError`

**해결**:
1. `config.yaml`이 최신인지 확인
   ```bash
   python config/build_config.py
   ```
2. LiteLLM 재시작
   ```bash
   docker-compose restart litellm
   ```
3. 모델 이름이 `config.yaml`에 있는지 확인
   ```bash
   grep "model_name: your-model" config.yaml
   ```

## 📚 Additional Resources

- [LiteLLM Docs](https://docs.litellm.ai/)
- [Provider API Docs](../docs/)
- [Migration Plan](./MIGRATION_PLAN.md) - Future DB migration

## 🔄 Future: Database Migration

현재는 YAML 기반이지만, 향후 PostgreSQL로 마이그레이션 예정:
- Dynamic configuration (no restart)
- Web UI for management
- Usage tracking & analytics
- Multi-tenant support

자세한 내용은 [MIGRATION_PLAN.md](./MIGRATION_PLAN.md) 참조

## 💡 Tips

1. **테스트 환경에서 먼저 시도**
   ```bash
   # dev 환경에서 테스트
   docker-compose -f docker-compose.dev.yml --env-file .env.dev up -d
   ```

2. **Git으로 버전 관리**
   ```bash
   # config.yaml은 .gitignore에 추가 (자동 생성되므로)
   echo "config.yaml" >> .gitignore

   # provider configs는 Git으로 관리
   git add config/providers/*.yaml
   git add config/enabled.yaml
   ```

3. **프로바이더별 비용 추적**
   - `model_info`의 `*_cost_per_token` 활용
   - ClickHouse로 사용량 집계
   - 월별 리포트 생성

4. **Fallback 설정**
   ```yaml
   # 향후 DB 마이그레이션 후 지원
   models:
     - model_name: primary-model
       fallback_model: backup-model  # Primary 실패 시 사용
   ```
