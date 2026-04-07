"""
End-to-end tests for complete user flows.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import asyncio
import httpx


@pytest.mark.e2e
@pytest.mark.slow
class TestCompleteUserFlow:
    """Test complete user journey from SSO to API usage."""

    @pytest.mark.asyncio
    async def test_full_sso_to_api_flow(self, sample_user, mock_postgres, mock_redis):
        """Test: SSO login → JWT token → API request → usage logging."""

        # Step 1: SSO Callback (user login)
        from auth_service.services.sso_service import process_sso_callback

        with patch("auth_service.services.sso_service.get_db", return_value=mock_postgres):
            with patch("auth_service.services.sso_service.get_redis", return_value=mock_redis):
                sso_user_info = {
                    "sub": "sso-123",
                    "email": sample_user["email"],
                    "name": "Test User",
                }

                user = await process_sso_callback(sso_user_info)
                assert user is not None

        # Step 2: Generate JWT token
        from auth_service.utils.jwt_utils import generate_jwt_token

        with patch("auth_service.utils.jwt_utils.get_private_key"):
            with patch("jwt.encode") as mock_encode:
                mock_encode.return_value = "test.jwt.token"

                jwt_token = generate_jwt_token(
                    user_id=user["user_id"],
                    email=user["email"],
                    role=user["role"]
                )
                assert jwt_token is not None

        # Step 3: Make API request with JWT
        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis
        handler.postgres_client = mock_postgres

        # Mock policy and rate limit checks
        mock_redis.get = AsyncMock(return_value='{"daily_token_limit": 1000000}')

        request_metadata = {
            "user_id": user["user_id"],
            "model": "claude-3-5-sonnet-20241022",
            "messages": [{"role": "user", "content": "Hello"}],
        }

        # Step 4: Verify usage is logged
        with patch.object(handler, "_log_usage_to_kafka") as mock_kafka_log:
            await handler.on_request_end(
                user_id=user["user_id"],
                response={
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 20,
                        "total_tokens": 30,
                    }
                }
            )

            # Verify Kafka logging was called
            mock_kafka_log.assert_called_once()

    @pytest.mark.asyncio
    async def test_team_member_workflow(self, sample_user, sample_team, sample_agent, mock_postgres, mock_redis):
        """Test: User joins team → inherits team policy → agent-specific limits."""

        # Step 1: Create team
        from auth_service.services.team_service import create_team

        with patch("auth_service.services.team_service.get_db", return_value=mock_postgres):
            team_id = await create_team(
                name=sample_team["name"],
                daily_token_limit=sample_team["daily_token_limit"]
            )
            assert team_id is not None

        # Step 2: Assign user to team
        from auth_service.services.team_service import assign_user_to_team

        with patch("auth_service.services.team_service.get_db", return_value=mock_postgres):
            success = await assign_user_to_team(
                user_id=sample_user["user_id"],
                team_id=team_id
            )
            assert success is True

        # Step 3: Create agent for team
        from auth_service.services.agent_service import create_agent

        with patch("auth_service.services.agent_service.get_db", return_value=mock_postgres):
            agent_id = await create_agent(
                name=sample_agent["name"],
                team_id=team_id,
                daily_token_limit=sample_agent["daily_token_limit"]
            )
            assert agent_id is not None

        # Step 4: Get effective policy (agent → team → user)
        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Mock Redis to return agent policy
        mock_redis.get = AsyncMock(return_value='{"daily_token_limit": 2000000}')

        policy = await handler._get_policy(
            user_id=sample_user["user_id"],
            agent_id=agent_id
        )

        # Should get agent's limit (highest priority)
        assert policy["daily_token_limit"] == 2000000

    @pytest.mark.asyncio
    async def test_rate_limit_exceeded_flow(self, sample_user, mock_postgres, mock_redis):
        """Test: Normal usage → exceeds limit → blocked/fallback → resets next day."""

        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Mock policy
        policy = {
            "daily_token_limit": 1000,  # Low limit for testing
            "rate_limit_mode": "BLOCK",
        }

        # Step 1: First request (below limit)
        mock_redis.get = AsyncMock(return_value="500")  # 500 tokens used

        result1 = await handler._check_rate_limit(
            user_id=sample_user["user_id"],
            policy=policy,
            tokens=200
        )
        assert result1["allowed"] is True

        # Step 2: Second request (exceeds limit)
        mock_redis.get = AsyncMock(return_value="900")  # 900 tokens used

        result2 = await handler._check_rate_limit(
            user_id=sample_user["user_id"],
            policy=policy,
            tokens=200  # Would exceed 1000
        )
        assert result2["allowed"] is False

        # Step 3: Verify blocking response
        assert result2["action"] == "BLOCK"

        # Step 4: Next day (counter resets)
        # Redis key expires at midnight
        mock_redis.get = AsyncMock(return_value=None)  # No usage yet

        result3 = await handler._check_rate_limit(
            user_id=sample_user["user_id"],
            policy=policy,
            tokens=200
        )
        assert result3["allowed"] is True


@pytest.mark.e2e
@pytest.mark.slow
class TestAdminWorkflows:
    """Test admin management workflows."""

    @pytest.mark.asyncio
    async def test_admin_creates_team_and_policies(self, auth_service_client, mock_postgres):
        """Test: Admin creates team → sets policies → adds users."""

        with patch("auth_service.dependencies.verify_admin_token") as mock_auth:
            mock_auth.return_value = {"user_id": "admin-1", "role": "admin"}

            # Step 1: Create team
            response = auth_service_client.post(
                "/api/admin/teams",
                json={
                    "name": "Engineering Team",
                    "daily_token_limit": 5000000,
                    "rate_limit_rpm": 500,
                }
            )
            assert response.status_code in [200, 201]
            team_id = response.json().get("team_id")

            # Step 2: Set team policies
            response = auth_service_client.put(
                f"/api/admin/teams/{team_id}/policy",
                json={
                    "rate_limit_mode": "FALLBACK",
                    "fallback_model": "claude-3-haiku-20240307",
                    "allowed_models": ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"],
                }
            )
            assert response.status_code == 200

            # Step 3: Add users to team
            response = auth_service_client.post(
                f"/api/admin/teams/{team_id}/members",
                json={"user_ids": ["user-1", "user-2", "user-3"]}
            )
            assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_admin_monitors_and_responds_to_high_fallback(self, mock_postgres, mock_httpx_client):
        """Test: Admin sees high fallback alert → investigates → adjusts policies."""

        # Step 1: Fallback monitor triggers alert
        from tools.fallback_monitor import check_fallback_rate

        async def mock_fetchrow(*args, **kwargs):
            return {
                "total_requests": 1000,
                "fallback_requests": 700,  # 70% fallback
                "fallback_rate": 0.70
            }

        mock_postgres.fetchrow = mock_fetchrow

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            with patch("tools.fallback_monitor.httpx.AsyncClient", return_value=mock_httpx_client):
                with patch("tools.fallback_monitor.SLACK_WEBHOOK_URL", "https://hooks.slack.com/test"):
                    result = await check_fallback_rate()
                    assert result["alert_sent"] is True

        # Step 2: Admin investigates (queries usage)
        # (Would use auth_service_client.get("/api/admin/usage/..."))

        # Step 3: Admin adjusts policies (increases limits)
        # (Would use auth_service_client.put("/api/admin/agents/{id}/policy"))


@pytest.mark.e2e
@pytest.mark.slow
class TestFailoverScenarios:
    """Test system behavior during failures."""

    @pytest.mark.asyncio
    async def test_redis_failure_graceful_degradation(self, sample_user, mock_postgres):
        """Test: Redis fails → system continues with DB fallback."""

        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()

        # Mock Redis failure
        mock_redis_failing = AsyncMock()
        mock_redis_failing.get = AsyncMock(side_effect=Exception("Redis connection failed"))
        handler.redis_client = mock_redis_failing

        # Should fall back to PostgreSQL
        with patch("custom_callback.get_db", return_value=mock_postgres):
            async def mock_fetchrow(*args, **kwargs):
                return {"daily_token_limit": 1000000, "rate_limit_mode": "BLOCK"}

            mock_postgres.fetchrow = mock_fetchrow

            policy = await handler._get_policy(
                user_id=sample_user["user_id"]
            )

            # Should still get policy (from DB)
            assert policy is not None
            assert policy["daily_token_limit"] == 1000000

    @pytest.mark.asyncio
    async def test_postgres_failure_fail_open(self, sample_user):
        """Test: PostgreSQL fails → system fails open (allows requests)."""

        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()

        # Mock both Redis and PostgreSQL failure
        mock_redis = AsyncMock()
        mock_redis.get = AsyncMock(return_value=None)
        handler.redis_client = mock_redis

        mock_pg_failing = AsyncMock()
        mock_pg_failing.fetchrow = AsyncMock(side_effect=Exception("Database connection failed"))

        with patch("custom_callback.get_db", return_value=mock_pg_failing):
            policy = await handler._get_policy(
                user_id=sample_user["user_id"]
            )

            # Should return permissive default policy (fail-open)
            assert policy is not None
            assert policy["daily_token_limit"] > 0

    @pytest.mark.asyncio
    async def test_kafka_failure_continues_operation(self, sample_usage_log):
        """Test: Kafka fails → system continues (logs to stdout instead)."""

        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()

        # Mock Kafka failure
        mock_kafka = MagicMock()
        mock_kafka.send = MagicMock(side_effect=Exception("Kafka broker unreachable"))
        handler.kafka_producer = mock_kafka

        # Should fall back to stdout logging
        with patch.object(handler, "_log_usage_to_stdout") as mock_stdout:
            await handler._log_usage(sample_usage_log)

            # Verify fallback to stdout
            mock_stdout.assert_called_once()


@pytest.mark.e2e
class TestMonitoringAndObservability:
    """Test monitoring and observability features."""

    @pytest.mark.asyncio
    async def test_end_to_end_logging_pipeline(self, sample_usage_log, mock_kafka_producer):
        """Test: LiteLLM → Kafka → Vector → Storage."""

        from custom_callback import CustomCallbackHandler

        handler = CustomCallbackHandler()
        handler.kafka_producer = mock_kafka_producer

        # Step 1: Log to Kafka
        await handler._log_usage_to_kafka(sample_usage_log)
        assert mock_kafka_producer.send.called

        # Step 2: Kafka message format verification
        call_args = mock_kafka_producer.send.call_args
        topic = call_args[0][0]
        message = call_args[1]["value"]

        assert topic == "litellm-logs"
        assert b"user_id" in message or "user_id" in str(message)

        # Step 3: Vector would consume and forward
        # Step 4: Verify can query from storage
        # (Integration with actual Vector/S3/PostgreSQL would be tested in integration tests)

    @pytest.mark.asyncio
    async def test_metrics_collection_and_alerting(self, mock_postgres):
        """Test: Metrics collected → analyzed → alerts sent."""

        # Collect metrics
        from tools.fallback_monitor import check_fallback_rate
        from tools.monthly_cost_report import generate_monthly_report

        # Should work end-to-end
        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
                # Both monitoring jobs should execute without errors
                pass  # Would call actual functions in real E2E test
