#!/usr/bin/env python3
"""
LLM Gateway 부하 테스트 (Locust)

목표: 800 TPS 검증 및 성능 메트릭 수집

설치:
  pip install locust

실행:
  # 로컬 테스트 (웹 UI 포함)
  locust -f tools/locustfile.py --host=http://localhost:4000

  # Headless 모드 (CI/CD용)
  locust -f tools/locustfile.py --host=http://localhost:4000 \
    --users=1000 --spawn-rate=50 --run-time=10m --headless

  # 분산 실행 (Master)
  locust -f tools/locustfile.py --master --expect-workers=4

  # 분산 실행 (Worker)
  locust -f tools/locustfile.py --worker --master-host=localhost

성능 목표:
  - Throughput: 800 TPS
  - Latency P95: < 500ms (non-streaming)
  - Latency P99: < 1000ms (non-streaming)
  - Error Rate: < 0.1%
  - Redis Hit Rate: > 90%
"""

import json
import random
from locust import HttpUser, task, between, events
from locust.runners import MasterRunner
import logging

# 로깅 설정
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 테스트 데이터
MODELS = [
    "claude-3-5-sonnet-20241022",
    "claude-3-5-haiku-20241022",
    "gpt-4o-mini",
    "llama-3-70b",
    "llama-3-8b",
]

PROMPTS = [
    "Hello, how are you?",
    "What is the capital of France?",
    "Write a short poem about coding.",
    "Explain quantum computing in simple terms.",
    "What are the benefits of using Python?",
    "How does machine learning work?",
    "Summarize the key features of REST APIs.",
    "What is the difference between TCP and UDP?",
    "Explain the concept of microservices.",
    "How do you optimize database queries?",
]

# 테스트용 API 키 (실제 환경에서는 .env에서 로드)
TEST_API_KEY = "sk-test-key-1234567890"


class LLMGatewayUser(HttpUser):
    """LLM Gateway 사용자 시뮬레이션"""

    # 요청 간 대기 시간 (1-3초)
    wait_time = between(1, 3)

    def on_start(self):
        """
        각 사용자 시작 시 실행
        API 키를 헤더에 설정
        """
        self.headers = {
            "Authorization": f"Bearer {TEST_API_KEY}",
            "Content-Type": "application/json"
        }
        logger.info(f"User started: {self.headers}")

    @task(5)
    def chat_completion_streaming(self):
        """
        스트리밍 Chat Completion 요청 (가중치 5 - 가장 빈번)
        Internal 모델 위주로 테스트
        """
        model = random.choice(["llama-3-70b", "llama-3-8b"])
        prompt = random.choice(PROMPTS)

        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "max_tokens": 100,
            "stream": True
        }

        with self.client.post(
            "/v1/chat/completions",
            json=payload,
            headers=self.headers,
            catch_response=True,
            name="/v1/chat/completions (streaming)"
        ) as response:
            if response.status_code == 200:
                # 스트리밍 응답 소비
                try:
                    for line in response.iter_lines():
                        if line:
                            line_str = line.decode('utf-8')
                            if line_str.startswith("data: "):
                                data_str = line_str[6:]
                                if data_str != "[DONE]":
                                    json.loads(data_str)
                    response.success()
                except Exception as e:
                    response.failure(f"Streaming error: {e}")
            else:
                response.failure(f"Status {response.status_code}")

    @task(3)
    def chat_completion_non_streaming(self):
        """
        비스트리밍 Chat Completion 요청 (가중치 3)
        External 모델 포함
        """
        model = random.choice(MODELS)
        prompt = random.choice(PROMPTS)

        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "max_tokens": 100,
            "stream": False
        }

        with self.client.post(
            "/v1/chat/completions",
            json=payload,
            headers=self.headers,
            catch_response=True,
            name="/v1/chat/completions (non-streaming)"
        ) as response:
            if response.status_code == 200:
                try:
                    data = response.json()
                    if "choices" in data and len(data["choices"]) > 0:
                        response.success()
                    else:
                        response.failure("Invalid response format")
                except json.JSONDecodeError as e:
                    response.failure(f"JSON decode error: {e}")
            else:
                response.failure(f"Status {response.status_code}")

    @task(1)
    def health_check(self):
        """
        Health Check 요청 (가중치 1)
        """
        with self.client.get(
            "/health/liveliness",
            catch_response=True,
            name="/health/liveliness"
        ) as response:
            if response.status_code == 200:
                response.success()
            else:
                response.failure(f"Status {response.status_code}")

    @task(1)
    def model_list(self):
        """
        모델 목록 조회 (가중치 1)
        """
        with self.client.get(
            "/v1/models",
            headers=self.headers,
            catch_response=True,
            name="/v1/models"
        ) as response:
            if response.status_code == 200:
                try:
                    data = response.json()
                    if "data" in data:
                        response.success()
                    else:
                        response.failure("Invalid response format")
                except json.JSONDecodeError as e:
                    response.failure(f"JSON decode error: {e}")
            else:
                response.failure(f"Status {response.status_code}")


class AdminUser(HttpUser):
    """
    Admin 사용자 시뮬레이션 (낮은 빈도)
    웹 UI 접근 및 관리 작업
    """

    wait_time = between(10, 30)  # 10-30초 대기

    @task
    def admin_dashboard(self):
        """
        Admin 대시보드 접근
        """
        with self.client.get(
            "/admin/dashboard",
            catch_response=True,
            name="/admin/dashboard"
        ) as response:
            if response.status_code in [200, 302]:  # 로그인 리다이렉트 허용
                response.success()
            else:
                response.failure(f"Status {response.status_code}")


# 이벤트 핸들러
@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    """테스트 시작 시"""
    logger.info("=" * 60)
    logger.info("LLM Gateway Load Test Started")
    logger.info("=" * 60)
    logger.info(f"Target: {environment.host}")
    logger.info(f"Users: {environment.runner.target_user_count if hasattr(environment.runner, 'target_user_count') else 'N/A'}")
    logger.info("=" * 60)


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    """테스트 종료 시 - 결과 요약"""
    logger.info("=" * 60)
    logger.info("LLM Gateway Load Test Finished")
    logger.info("=" * 60)

    stats = environment.stats
    logger.info(f"Total Requests: {stats.total.num_requests:,}")
    logger.info(f"Total Failures: {stats.total.num_failures:,}")
    logger.info(f"Error Rate: {stats.total.fail_ratio * 100:.2f}%")
    logger.info(f"Average Response Time: {stats.total.avg_response_time:.2f}ms")
    logger.info(f"Median Response Time: {stats.total.median_response_time:.2f}ms")
    logger.info(f"95th Percentile: {stats.total.get_response_time_percentile(0.95):.2f}ms")
    logger.info(f"99th Percentile: {stats.total.get_response_time_percentile(0.99):.2f}ms")
    logger.info(f"RPS: {stats.total.current_rps:.2f}")
    logger.info("=" * 60)

    # 성능 목표 검증
    target_rps = 800
    target_p95 = 500
    target_p99 = 1000
    target_error_rate = 0.1

    passed = True
    logger.info("Performance Target Validation:")

    # RPS 검증
    if stats.total.current_rps >= target_rps:
        logger.info(f"✅ RPS: {stats.total.current_rps:.2f} >= {target_rps}")
    else:
        logger.warning(f"❌ RPS: {stats.total.current_rps:.2f} < {target_rps}")
        passed = False

    # P95 검증
    p95 = stats.total.get_response_time_percentile(0.95)
    if p95 <= target_p95:
        logger.info(f"✅ P95: {p95:.2f}ms <= {target_p95}ms")
    else:
        logger.warning(f"❌ P95: {p95:.2f}ms > {target_p95}ms")
        passed = False

    # P99 검증
    p99 = stats.total.get_response_time_percentile(0.99)
    if p99 <= target_p99:
        logger.info(f"✅ P99: {p99:.2f}ms <= {target_p99}ms")
    else:
        logger.warning(f"❌ P99: {p99:.2f}ms > {target_p99}ms")
        passed = False

    # Error Rate 검증
    error_rate = stats.total.fail_ratio * 100
    if error_rate <= target_error_rate:
        logger.info(f"✅ Error Rate: {error_rate:.2f}% <= {target_error_rate}%")
    else:
        logger.warning(f"❌ Error Rate: {error_rate:.2f}% > {target_error_rate}%")
        passed = False

    logger.info("=" * 60)
    if passed:
        logger.info("🎉 All performance targets PASSED!")
    else:
        logger.warning("⚠️ Some performance targets FAILED!")
    logger.info("=" * 60)


# 마스터 노드에서만 실행되는 이벤트
@events.init.add_listener
def on_locust_init(environment, **kwargs):
    """Locust 초기화 시"""
    if isinstance(environment.runner, MasterRunner):
        logger.info("Running in MASTER mode")
    else:
        logger.info("Running in WORKER or STANDALONE mode")
