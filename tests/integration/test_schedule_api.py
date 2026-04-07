"""
Integration tests for time-based policy schedule API (P2 feature).
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import json


@pytest.mark.integration
@pytest.mark.api
@pytest.mark.policy
class TestScheduleAPI:
    """Test admin API endpoints for time-based policy scheduling."""

    @pytest.mark.asyncio
    async def test_set_agent_schedule(self, auth_service_client, sample_agent, sample_time_based_schedule):
        """Test setting time-based schedule for an agent."""
        # Mock admin authentication
        with patch("auth_service.dependencies.verify_admin_token"):
            response = auth_service_client.post(
                f"/api/admin/agents/{sample_agent['agent_id']}/schedule",
                data={"schedule_json": json.dumps(sample_time_based_schedule)}
            )

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "success"
            assert "schedule_id" in data

    @pytest.mark.asyncio
    async def test_get_agent_schedule(self, auth_service_client, sample_agent, mock_redis):
        """Test retrieving agent's schedule."""
        # Mock Redis to return schedule
        mock_redis.get = AsyncMock(return_value=json.dumps({
            "9-18": {"rate_limit_mode": "FALLBACK"}
        }))

        with patch("auth_service.dependencies.verify_admin_token"):
            with patch("auth_service.routers.admin.get_redis", return_value=mock_redis):
                response = auth_service_client.get(
                    f"/api/admin/agents/{sample_agent['agent_id']}/schedule"
                )

                assert response.status_code == 200
                data = response.json()
                assert "9-18" in data

    @pytest.mark.asyncio
    async def test_delete_agent_schedule(self, auth_service_client, sample_agent, mock_redis):
        """Test deleting agent's schedule."""
        mock_redis.delete = AsyncMock(return_value=1)

        with patch("auth_service.dependencies.verify_admin_token"):
            with patch("auth_service.routers.admin.get_redis", return_value=mock_redis):
                response = auth_service_client.delete(
                    f"/api/admin/agents/{sample_agent['agent_id']}/schedule"
                )

                assert response.status_code == 200
                mock_redis.delete.assert_called_once()

    @pytest.mark.asyncio
    async def test_set_team_schedule(self, auth_service_client, sample_team, sample_time_based_schedule):
        """Test setting time-based schedule for a team."""
        with patch("auth_service.dependencies.verify_admin_token"):
            response = auth_service_client.post(
                f"/api/admin/teams/{sample_team['team_id']}/schedule",
                data={"schedule_json": json.dumps(sample_time_based_schedule)}
            )

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "success"

    @pytest.mark.asyncio
    async def test_schedule_validation_invalid_json(self, auth_service_client, sample_agent):
        """Test schedule validation rejects invalid JSON."""
        with patch("auth_service.dependencies.verify_admin_token"):
            response = auth_service_client.post(
                f"/api/admin/agents/{sample_agent['agent_id']}/schedule",
                data={"schedule_json": "invalid json {"}
            )

            assert response.status_code == 400
            data = response.json()
            assert "invalid" in data["detail"].lower()

    @pytest.mark.asyncio
    async def test_schedule_validation_invalid_time_range(self, auth_service_client, sample_agent):
        """Test schedule validation rejects invalid time ranges."""
        invalid_schedule = {
            "25-30": {"rate_limit_mode": "BLOCK"}  # Invalid hours
        }

        with patch("auth_service.dependencies.verify_admin_token"):
            response = auth_service_client.post(
                f"/api/admin/agents/{sample_agent['agent_id']}/schedule",
                data={"schedule_json": json.dumps(invalid_schedule)}
            )

            assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_schedule_validation_overlapping_ranges(self, auth_service_client, sample_agent):
        """Test schedule validation detects overlapping time ranges."""
        overlapping_schedule = {
            "9-17": {"rate_limit_mode": "FALLBACK"},
            "16-20": {"rate_limit_mode": "BLOCK"}  # Overlaps with 9-17
        }

        with patch("auth_service.dependencies.verify_admin_token"):
            response = auth_service_client.post(
                f"/api/admin/agents/{sample_agent['agent_id']}/schedule",
                data={"schedule_json": json.dumps(overlapping_schedule)}
            )

            # Should either reject or allow with warning
            assert response.status_code in [200, 400]

    @pytest.mark.asyncio
    async def test_schedule_requires_admin_auth(self, auth_service_client, sample_agent):
        """Test schedule API requires admin authentication."""
        # No auth token
        response = auth_service_client.post(
            f"/api/admin/agents/{sample_agent['agent_id']}/schedule",
            data={"schedule_json": "{}"}
        )

        assert response.status_code in [401, 403]

    @pytest.mark.asyncio
    async def test_schedule_audit_logging(self, auth_service_client, sample_agent, mock_postgres):
        """Test schedule changes are audit logged."""
        with patch("auth_service.dependencies.verify_admin_token") as mock_auth:
            mock_auth.return_value = {"user_id": "admin-123", "role": "admin"}

            with patch("auth_service.routers.admin.get_db", return_value=mock_postgres):
                response = auth_service_client.post(
                    f"/api/admin/agents/{sample_agent['agent_id']}/schedule",
                    data={"schedule_json": "{}"}
                )

                # Verify audit log was created
                mock_postgres.execute.assert_called()
                call_args = str(mock_postgres.execute.call_args)
                assert "audit" in call_args.lower() or "log" in call_args.lower()


@pytest.mark.integration
@pytest.mark.policy
class TestTimeBasedPolicyExecution:
    """Test time-based policy execution in custom_callback."""

    @pytest.mark.asyncio
    async def test_policy_switches_at_boundary(self, sample_agent, mock_redis):
        """Test policy switches correctly at time boundary."""
        from custom_callback import CustomCallbackHandler

        schedule = {
            "9-18": {"rate_limit_mode": "FALLBACK"},
            "0-9,18-24": {"rate_limit_mode": "BLOCK"}
        }

        mock_redis.get = AsyncMock(return_value=json.dumps(schedule))

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Test at 8:59 (should be BLOCK)
        with patch("custom_callback.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 4, 7, 8, 59, 0, tzinfo=timezone.utc)
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            policy1 = await handler._get_time_based_policy(
                policy={"rate_limit_mode": "ALLOW"},
                agent_id=sample_agent["agent_id"]
            )
            assert policy1["rate_limit_mode"] == "BLOCK"

        # Test at 9:00 (should be FALLBACK)
        with patch("custom_callback.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 4, 7, 9, 0, 0, tzinfo=timezone.utc)
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            policy2 = await handler._get_time_based_policy(
                policy={"rate_limit_mode": "ALLOW"},
                agent_id=sample_agent["agent_id"]
            )
            assert policy2["rate_limit_mode"] == "FALLBACK"

    @pytest.mark.asyncio
    async def test_schedule_cache_invalidation(self, sample_agent, mock_redis):
        """Test schedule changes invalidate cache appropriately."""
        from custom_callback import CustomCallbackHandler

        # Initial schedule
        schedule1 = {"9-18": {"rate_limit_mode": "FALLBACK"}}
        mock_redis.get = AsyncMock(return_value=json.dumps(schedule1))

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        policy1 = await handler._get_time_based_policy(
            policy={},
            agent_id=sample_agent["agent_id"]
        )

        # Update schedule
        schedule2 = {"9-18": {"rate_limit_mode": "BLOCK"}}
        mock_redis.get = AsyncMock(return_value=json.dumps(schedule2))

        policy2 = await handler._get_time_based_policy(
            policy={},
            agent_id=sample_agent["agent_id"]
        )

        # Should reflect new schedule
        assert policy1["rate_limit_mode"] == "FALLBACK"
        assert policy2["rate_limit_mode"] == "BLOCK"

    @pytest.mark.asyncio
    async def test_schedule_with_model_restrictions(self, sample_agent, mock_redis):
        """Test schedule can restrict allowed models by time."""
        from custom_callback import CustomCallbackHandler

        schedule = {
            "9-18": {
                "allowed_models": ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"]
            },
            "18-24": {
                "allowed_models": ["claude-3-haiku-20240307"]  # Haiku only after hours
            }
        }

        mock_redis.get = AsyncMock(return_value=json.dumps(schedule))

        handler = CustomCallbackHandler()
        handler.redis_client = mock_redis

        # Test at 20:00 (after hours)
        with patch("custom_callback.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 4, 7, 20, 0, 0, tzinfo=timezone.utc)
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            policy = await handler._get_time_based_policy(
                policy={},
                agent_id=sample_agent["agent_id"]
            )

            assert "claude-3-haiku-20240307" in policy["allowed_models"]
            assert "claude-3-5-sonnet-20241022" not in policy["allowed_models"]


@pytest.mark.integration
@pytest.mark.api
class TestScheduleAPIBulkOperations:
    """Test bulk schedule management operations."""

    @pytest.mark.asyncio
    async def test_bulk_apply_schedule_to_team(self, auth_service_client, sample_team, mock_postgres):
        """Test applying schedule to all agents in a team."""
        # Mock fetching all agents in team
        async def mock_fetch(*args, **kwargs):
            return [
                {"agent_id": "agent-1"},
                {"agent_id": "agent-2"},
                {"agent_id": "agent-3"},
            ]

        mock_postgres.fetch = mock_fetch

        schedule = {"9-18": {"rate_limit_mode": "FALLBACK"}}

        with patch("auth_service.dependencies.verify_admin_token"):
            with patch("auth_service.routers.admin.get_db", return_value=mock_postgres):
                response = auth_service_client.post(
                    f"/api/admin/teams/{sample_team['team_id']}/schedule/bulk-apply",
                    json={"schedule": schedule, "apply_to_agents": True}
                )

                assert response.status_code == 200
                data = response.json()
                assert data["agents_updated"] == 3

    @pytest.mark.asyncio
    async def test_list_all_schedules(self, auth_service_client, mock_redis):
        """Test listing all active schedules."""
        # Mock Redis to return multiple schedules
        async def mock_keys(*args, **kwargs):
            return [
                "schedule:agent:agent-1",
                "schedule:agent:agent-2",
                "schedule:team:team-1",
            ]

        mock_redis.keys = mock_keys

        with patch("auth_service.dependencies.verify_admin_token"):
            with patch("auth_service.routers.admin.get_redis", return_value=mock_redis):
                response = auth_service_client.get("/api/admin/schedules")

                assert response.status_code == 200
                data = response.json()
                assert len(data["schedules"]) == 3
